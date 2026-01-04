"""
Restaurant API Routes

These endpoints support multi-restaurant operations with MongoDB.
All restaurant-specific endpoints require a restaurant_id (from party code).
"""

import os
import requests
from flask import Blueprint, request, jsonify, session
from database import (
    # Restaurant
    create_restaurant, get_restaurant_by_code, get_restaurant_by_id, update_restaurant_vapi,
    # Menu
    get_menu, get_menu_item, get_menu_item_by_name, create_menu_item, 
    update_menu_item, delete_menu_item, update_menu_item_availability,
    # Orders
    create_order, add_item_to_order, remove_item_from_order,
    get_order, get_orders, update_order_status, get_orders_by_phone,
    # Reservations
    create_reservation, get_reservations, cancel_reservation, get_reservations_by_phone
)
from dotenv import load_dotenv

load_dotenv()

api = Blueprint('api', __name__, url_prefix='/api')


def get_restaurant_id():
    """Get restaurant_id from request headers or query params"""
    return request.headers.get('X-Restaurant-ID') or request.args.get('restaurant_id')


# ============ RESTAURANT MANAGEMENT ============

@api.route('/restaurant/create', methods=['POST'])
def api_create_restaurant():
    """
    Create a new restaurant
    
    Body: {
        "name": "Restaurant Name",
        "vapi_api_key": "xxx",
        "anthropic_api_key": "xxx",
        "server_url": "https://xxx.ngrok.io" (optional, needed for voice tools)
    }
    """
    data = request.get_json()
    
    name = data.get('name')
    vapi_api_key = os.getenv("VAPI_API_KEY")
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY")
    server_url = data.get('server_url')
    
    if not name:
        return jsonify({"success": False, "error": "Restaurant name is required"}), 400
    
    if not vapi_api_key:
        return jsonify({"success": False, "error": "Vapi API key is required"}), 400
    
    if not anthropic_api_key:
        return jsonify({"success": False, "error": "Anthropic API key is required"}), 400
    
    try:
        # Get client IP
        client_ip = request.remote_addr
        
        # Create restaurant in database
        restaurant = create_restaurant(name, client_ip)
        restaurant_id = str(restaurant["_id"])
        
        # Try to create Vapi phone number and assistant
        phone_number = None
        assistant_id = None
        
        try:
            vapi_result = setup_vapi_for_restaurant(
                restaurant_id=restaurant_id,
                restaurant_name=name,
                vapi_api_key=vapi_api_key,
                server_url=server_url
            )
            phone_number = vapi_result.get("phone_number")
            assistant_id = vapi_result.get("assistant_id")
            
            # Update restaurant with Vapi details
            update_restaurant_vapi(restaurant_id, phone_number, assistant_id)
        except Exception as e:
            print(f"Warning: Vapi setup failed: {e}")
            # Continue without Vapi - can be set up later
        
        return jsonify({
            "success": True,
            "restaurant_id": restaurant_id,
            "restaurant_name": name,
            "party_code": restaurant["party_code"],
            "phone_number": phone_number,
            "assistant_id": assistant_id,
            "tools_configured": bool(server_url)
        }), 201
        
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@api.route('/restaurant/join/<party_code>', methods=['GET'])
def api_join_restaurant(party_code):
    """Join a restaurant using party code"""
    restaurant = get_restaurant_by_code(party_code.upper())
    
    if not restaurant:
        return jsonify({"success": False, "error": "Invalid party code"}), 404
    
    return jsonify({
        "success": True,
        "restaurant_id": str(restaurant["_id"]),
        "restaurant_name": restaurant["name"],
        "party_code": restaurant["party_code"],
        "phone_number": restaurant.get("vapi_phone_number")
    })


@api.route('/restaurant/<restaurant_id>', methods=['GET'])
def api_get_restaurant(restaurant_id):
    """Get restaurant details"""
    restaurant = get_restaurant_by_id(restaurant_id)
    
    if not restaurant:
        return jsonify({"success": False, "error": "Restaurant not found"}), 404
    
    return jsonify({
        "success": True,
        "data": {
            "id": str(restaurant["_id"]),
            "name": restaurant["name"],
            "party_code": restaurant["party_code"],
            "phone_number": restaurant.get("vapi_phone_number"),
            "created_at": restaurant.get("created_at")
        }
    })


def setup_vapi_for_restaurant(restaurant_id: str, restaurant_name: str, vapi_api_key: str, server_url: str = None) -> dict:
    """Set up Vapi assistant and phone number for a restaurant.
    
    Uses Custom LLM mode - Vapi forwards transcribed text to our server,
    we process with Claude + tools locally, and return the response.
    """
    
    headers = {
        "Authorization": f"Bearer {vapi_api_key}",
        "Content-Type": "application/json"
    }
    
    # Server URL is required for custom LLM
    if not server_url:
        server_url = os.environ.get("SERVER_URL", "")
    
    if not server_url:
        raise Exception("Server URL is required for voice assistant. Please provide your ngrok URL.")
    
    # Create assistant config with Custom LLM
    assistant_config = {
        "name": f"{restaurant_name} Voice Assistant",
        "model": {
            "provider": "custom-llm",
            "url": f"{server_url}/vapi/{restaurant_id}/chat/completions",
            "model": "claude-sonnet-4-20250514"
        },
        "voice": {
            "provider": "11labs",
            "voiceId": "21m00Tcm4TlvDq8ikWAM",
            "model": "eleven_flash_v2_5"
        },
        "transcriber": {
            "provider": "deepgram",
            "model": "nova-2",
            "language": "en"
        },
        "firstMessage": f"Hello! Welcome to {restaurant_name}. How can I help you today?",
        "endCallMessage": "Thank you for calling! Goodbye."
    }
    
    # Create assistant
    response = requests.post(
        "https://api.vapi.ai/assistant",
        headers=headers,
        json=assistant_config
    )
    
    if response.status_code != 201:
        raise Exception(f"Failed to create assistant: {response.text}")
    
    assistant = response.json()
    assistant_id = assistant["id"]
    
    # Try to get an existing phone number or create one
    phone_number = None
    
    # List existing numbers
    numbers_response = requests.get("https://api.vapi.ai/phone-number", headers=headers)
    
    if numbers_response.status_code == 200:
        numbers = numbers_response.json()
        
        # Find an unassigned number or use the first one
        for num in numbers:
            if not num.get("assistantId"):
                phone_number = num.get("phoneNumber", num.get("number"))
                phone_id = num["id"]
                break
        
        if not phone_number and numbers:
            # Use first number
            phone_number = numbers[0].get("phoneNumber", numbers[0].get("number"))
            phone_id = numbers[0]["id"]
        
        if phone_number:
            # Assign assistant to phone number
            requests.patch(
                f"https://api.vapi.ai/phone-number/{phone_id}",
                headers=headers,
                json={"assistantId": assistant_id}
            )
    
    # If no number exists, try to buy one
    if not phone_number:
        try:
            buy_response = requests.post(
                "https://api.vapi.ai/phone-number",
                headers=headers,
                json={
                    "provider": "vapi",
                    "assistantId": assistant_id,
                    "numberDesiredAreaCode": "415"
                }
            )
            if buy_response.status_code == 201:
                new_number = buy_response.json()
                phone_number = new_number.get("phoneNumber", new_number.get("number"))
        except:
            pass  # Phone number creation failed, continue without it
    
    return {
        "assistant_id": assistant_id,
        "phone_number": phone_number
    }


# ============ MENU ENDPOINTS ============

@api.route('/menu', methods=['GET'])
def api_get_menu():
    """Get menu items for a restaurant"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    category = request.args.get('category')
    items = get_menu(restaurant_id, category)
    
    return jsonify({
        "success": True,
        "data": items,
        "count": len(items)
    })


@api.route('/menu/<item_id>', methods=['GET'])
def api_get_menu_item(item_id):
    """Get a specific menu item"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    item = get_menu_item(restaurant_id, item_id)
    if item:
        return jsonify({"success": True, "data": item})
    return jsonify({"success": False, "error": "Item not found"}), 404


@api.route('/menu/search', methods=['GET'])
def api_search_menu():
    """Search menu by name"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    name = request.args.get('name', '')
    if not name:
        return jsonify({"success": False, "error": "Name parameter required"}), 400
    
    item = get_menu_item_by_name(restaurant_id, name)
    if item:
        return jsonify({"success": True, "data": item})
    return jsonify({"success": False, "error": f"No item found matching '{name}'"}), 404


@api.route('/menu', methods=['POST'])
def api_create_menu_item():
    """Create a new menu item"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    
    required = ['name', 'price', 'category']
    for field in required:
        if field not in data:
            return jsonify({"success": False, "error": f"{field} is required"}), 400
    
    item_id = create_menu_item(
        restaurant_id=restaurant_id,
        name=data['name'],
        price=data['price'],
        category=data['category'],
        description=data.get('description', '')
    )
    
    return jsonify({
        "success": True,
        "id": item_id,
        "message": f"Menu item '{data['name']}' created"
    }), 201


@api.route('/menu/<item_id>', methods=['PUT'])
def api_update_menu_item(item_id):
    """Update a menu item"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    
    success = update_menu_item(restaurant_id, item_id, data)
    if success:
        return jsonify({"success": True, "message": "Menu item updated"})
    return jsonify({"success": False, "error": "Item not found"}), 404


@api.route('/menu/<item_id>', methods=['DELETE'])
def api_delete_menu_item(item_id):
    """Delete a menu item"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    success = delete_menu_item(restaurant_id, item_id)
    if success:
        return jsonify({"success": True, "message": "Menu item deleted"})
    return jsonify({"success": False, "error": "Item not found"}), 404


@api.route('/menu/<item_id>/availability', methods=['PUT'])
def api_update_availability(item_id):
    """Update menu item availability"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    available = data.get('available', True)
    
    success = update_menu_item_availability(restaurant_id, item_id, available)
    if success:
        status = "available" if available else "sold out"
        return jsonify({"success": True, "message": f"Item marked as {status}"})
    return jsonify({"success": False, "error": "Item not found"}), 404


# ============ ORDER ENDPOINTS ============

@api.route('/orders', methods=['GET'])
def api_get_orders():
    """Get all orders for a restaurant"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    status = request.args.get('status')
    limit = request.args.get('limit', 50, type=int)
    
    orders = get_orders(restaurant_id, status, limit)
    
    return jsonify({
        "success": True,
        "data": orders,
        "count": len(orders)
    })


@api.route('/orders', methods=['POST'])
def api_create_order():
    """Create a new order"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    
    customer_name = data.get('customer_name')
    if not customer_name:
        return jsonify({"success": False, "error": "customer_name is required"}), 400
    
    order_id = create_order(
        restaurant_id=restaurant_id,
        customer_name=customer_name,
        customer_phone=data.get('customer_phone'),
        order_type=data.get('order_type', 'dine-in'),
        table_number=data.get('table_number'),
        notes=data.get('notes')
    )
    
    return jsonify({
        "success": True,
        "order_id": order_id,
        "message": f"Order created for {customer_name}"
    }), 201


@api.route('/orders/<order_id>', methods=['GET'])
def api_get_order(order_id):
    """Get order details"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    order = get_order(restaurant_id, order_id)
    if order:
        return jsonify({"success": True, "data": order})
    return jsonify({"success": False, "error": "Order not found"}), 404


@api.route('/orders/<order_id>/items', methods=['POST'])
def api_add_item_to_order(order_id):
    """Add item to an order"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    
    # Get menu item ID (either directly or by name)
    menu_item_id = data.get('menu_item_id')
    
    if not menu_item_id and data.get('item_name'):
        item = get_menu_item_by_name(restaurant_id, data['item_name'])
        if item:
            menu_item_id = item['id']
        else:
            return jsonify({
                "success": False,
                "error": f"Menu item '{data['item_name']}' not found"
            }), 404
    
    if not menu_item_id:
        return jsonify({
            "success": False,
            "error": "menu_item_id or item_name is required"
        }), 400
    
    quantity = data.get('quantity', 1)
    special_instructions = data.get('special_instructions')
    
    success = add_item_to_order(restaurant_id, order_id, menu_item_id, quantity, special_instructions)
    
    if success:
        order = get_order(restaurant_id, order_id)
        return jsonify({
            "success": True,
            "message": f"Item added to order",
            "order_total": order['total_amount'] if order else 0
        })
    return jsonify({"success": False, "error": "Failed to add item"}), 400


@api.route('/orders/<order_id>/items/<menu_item_id>', methods=['DELETE'])
def api_remove_item_from_order(order_id, menu_item_id):
    """Remove an item from an order"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    success = remove_item_from_order(restaurant_id, order_id, menu_item_id)
    if success:
        order = get_order(restaurant_id, order_id)
        return jsonify({
            "success": True,
            "message": "Item removed from order",
            "order_total": order['total_amount'] if order else 0
        })
    return jsonify({"success": False, "error": "Item not found in order"}), 404


@api.route('/orders/<order_id>/status', methods=['PUT'])
def api_update_order_status(order_id):
    """Update order status"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    status = data.get('status')
    
    if not status:
        return jsonify({"success": False, "error": "status is required"}), 400
    
    success = update_order_status(restaurant_id, order_id, status)
    if success:
        return jsonify({
            "success": True,
            "message": f"Order status updated to '{status}'"
        })
    return jsonify({
        "success": False,
        "error": "Failed to update. Check order ID and status value."
    }), 400


@api.route('/orders/phone/<phone>', methods=['GET'])
def api_get_orders_by_phone(phone):
    """Get orders by customer phone"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    orders = get_orders_by_phone(restaurant_id, phone)
    return jsonify({
        "success": True,
        "data": orders,
        "count": len(orders)
    })


# ============ RESERVATION ENDPOINTS ============

@api.route('/reservations', methods=['GET'])
def api_get_reservations():
    """Get reservations"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    date = request.args.get('date')
    reservations = get_reservations(restaurant_id, date)
    
    return jsonify({
        "success": True,
        "data": reservations,
        "count": len(reservations)
    })


@api.route('/reservations', methods=['POST'])
def api_create_reservation():
    """Create a new reservation"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    data = request.get_json()
    
    required = ['customer_name', 'customer_phone', 'party_size', 'reservation_date', 'reservation_time']
    for field in required:
        if field not in data:
            return jsonify({"success": False, "error": f"{field} is required"}), 400
    
    reservation_id = create_reservation(
        restaurant_id=restaurant_id,
        customer_name=data['customer_name'],
        customer_phone=data['customer_phone'],
        party_size=data['party_size'],
        reservation_date=data['reservation_date'],
        reservation_time=data['reservation_time'],
        notes=data.get('notes')
    )
    
    return jsonify({
        "success": True,
        "reservation_id": reservation_id,
        "message": f"Reservation confirmed for {data['customer_name']}"
    }), 201


@api.route('/reservations/<reservation_id>/cancel', methods=['PUT'])
def api_cancel_reservation(reservation_id):
    """Cancel a reservation"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    success = cancel_reservation(restaurant_id, reservation_id)
    if success:
        return jsonify({
            "success": True,
            "message": "Reservation cancelled"
        })
    return jsonify({"success": False, "error": "Reservation not found"}), 404


@api.route('/reservations/phone/<phone>', methods=['GET'])
def api_get_reservations_by_phone(phone):
    """Get reservations by customer phone"""
    restaurant_id = get_restaurant_id()
    if not restaurant_id:
        return jsonify({"success": False, "error": "Restaurant ID required"}), 400
    
    reservations = get_reservations_by_phone(restaurant_id, phone)
    return jsonify({
        "success": True,
        "data": reservations,
        "count": len(reservations)
    })
