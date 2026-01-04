"""
DineDash - Restaurant Voice Assistant Server
Multi-restaurant Order Management System with MongoDB

Uses Claude directly for voice processing (faster, no HTTP tool calls)

Run with: python server.py
"""

import os
import json
import threading
from flask import Flask, request, Response, render_template, jsonify
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "dinedash-secret-key")

# Import and register API routes
from api_routes import api
app.register_blueprint(api)

# Import database functions for tools
from database import (
    get_menu, get_menu_item_by_name, create_order, add_item_to_order,
    get_order, create_reservation, get_restaurant_by_id
)

# Track active calls to prevent duplicate orders
# Key: call_id, Value: {"order_id": str, "lock": threading.Lock()}
active_calls = {}
calls_lock = threading.Lock()

# Test MongoDB connection on startup
try:
    from database import get_db
    db = get_db()
    print("✅ Connected to MongoDB")
except Exception as e:
    print(f"❌ MongoDB connection failed: {e}")
    print("   Make sure MONGODB_URI is set in .env")

# Check Anthropic API key
anthropic_key = os.getenv("ANTHROPIC_API_KEY")
if anthropic_key:
    print(f"✅ Anthropic API key loaded ({anthropic_key[:10]}...)")
else:
    print("❌ ANTHROPIC_API_KEY not set in .env - voice calls will fail!")


# ============ CLAUDE TOOLS DEFINITION ============

TOOLS = [
    {
        "name": "get_menu",
        "description": "Get the restaurant menu items. Call this when customer asks about the menu or what's available.",
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "Optional category filter: appetizers, main, drinks, or desserts",
                    "enum": ["appetizers", "main", "drinks", "desserts"]
                }
            },
            "required": []
        }
    },
    {
        "name": "create_order",
        "description": "Create a new order for a customer. Call this ONCE after getting customer name and order type.",
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_name": {
                    "type": "string",
                    "description": "Customer's name"
                },
                "customer_phone": {
                    "type": "string",
                    "description": "Customer's phone number"
                },
                "order_type": {
                    "type": "string",
                    "description": "Type of order: dine-in, takeout, or delivery",
                    "enum": ["dine-in", "takeout", "delivery"]
                },
                "table_number": {
                    "type": "integer",
                    "description": "Table number for dine-in orders"
                }
            },
            "required": ["customer_name", "order_type"]
        }
    },
    {
        "name": "add_item_to_order",
        "description": "Add a menu item to an existing order. Use this for EVERY item after the order is created.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID returned from create_order"
                },
                "item_name": {
                    "type": "string",
                    "description": "Name of the menu item to add"
                },
                "quantity": {
                    "type": "integer",
                    "description": "Quantity of items to add",
                    "default": 1
                },
                "special_instructions": {
                    "type": "string",
                    "description": "Special instructions like 'no onions' or 'extra cheese'"
                }
            },
            "required": ["order_id", "item_name"]
        }
    },
    {
        "name": "get_order",
        "description": "Get the current order details including items and total price.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID to look up"
                }
            },
            "required": ["order_id"]
        }
    },
    {
        "name": "create_reservation",
        "description": "Make a table reservation for a customer.",
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_name": {
                    "type": "string",
                    "description": "Customer's name"
                },
                "customer_phone": {
                    "type": "string",
                    "description": "Customer's phone number"
                },
                "party_size": {
                    "type": "integer",
                    "description": "Number of people"
                },
                "reservation_date": {
                    "type": "string",
                    "description": "Date in YYYY-MM-DD format"
                },
                "reservation_time": {
                    "type": "string",
                    "description": "Time in HH:MM format (24-hour)"
                }
            },
            "required": ["customer_name", "customer_phone", "party_size", "reservation_date", "reservation_time"]
        }
    }
]


def execute_tool(restaurant_id: str, tool_name: str, tool_input: dict, call_id: str = None) -> str:
    """Execute a tool and return the result as a string"""
    
    try:
        if tool_name == "get_menu":
            category = tool_input.get("category")
            items = get_menu(restaurant_id, category)
            
            if items:
                menu_text = "Here's our menu:\n"
                for item in items:
                    menu_text += f"- {item['name']}: ${item['price']:.2f}"
                    if item.get('description'):
                        menu_text += f" - {item['description']}"
                    menu_text += "\n"
                return menu_text
            return "Sorry, no menu items found."
        
        elif tool_name == "create_order":
            # Check if we already have an order for this call
            if call_id and call_id in active_calls:
                existing_order_id = active_calls[call_id].get("order_id")
                if existing_order_id:
                    # Return existing order instead of creating new one
                    return f"Order already exists! Order ID is {existing_order_id}. I can add items to this order."
            
            order_id = create_order(
                restaurant_id=restaurant_id,
                customer_name=tool_input.get("customer_name", "Guest"),
                customer_phone=tool_input.get("customer_phone"),
                order_type=tool_input.get("order_type", "dine-in"),
                table_number=tool_input.get("table_number")
            )
            
            # Store the order_id for this call
            if call_id:
                with calls_lock:
                    if call_id not in active_calls:
                        active_calls[call_id] = {}
                    active_calls[call_id]["order_id"] = order_id
            
            return f"Order created! Order ID is {order_id}. Now I can add items to this order."
        
        elif tool_name == "add_item_to_order":
            order_id = tool_input.get("order_id")
            item_name = tool_input.get("item_name")
            quantity = tool_input.get("quantity", 1)
            special_instructions = tool_input.get("special_instructions")
            
            # If no order_id provided, try to get from active call
            if not order_id and call_id and call_id in active_calls:
                order_id = active_calls[call_id].get("order_id")
            
            if not order_id or not item_name:
                return "I need both the order ID and item name to add an item."
            
            # Find menu item by name
            item = get_menu_item_by_name(restaurant_id, item_name)
            if not item:
                return f"Sorry, I couldn't find '{item_name}' on the menu. Could you please check the name?"
            
            success = add_item_to_order(
                restaurant_id=restaurant_id,
                order_id=order_id,
                menu_item_id=item['id'],
                quantity=quantity,
                special_instructions=special_instructions
            )
            
            if success:
                order = get_order(restaurant_id, order_id)
                total = order['total_amount'] if order else 0
                return f"Added {quantity} {item['name']} to your order. Current total: ${total:.2f}"
            return f"Sorry, I couldn't add {item_name} to the order."
        
        elif tool_name == "get_order":
            order_id = tool_input.get("order_id")
            if not order_id:
                return "I need the order ID to look up the order."
            
            order = get_order(restaurant_id, order_id)
            
            if order:
                items_text = ""
                for item in order.get('items', []):
                    items_text += f"- {item['quantity']} {item['item_name']} (${item['price_at_order']:.2f} each)\n"
                
                if not items_text:
                    items_text = "No items yet.\n"
                
                return f"Order for {order['customer_name']}:\n{items_text}Total: ${order['total_amount']:.2f}"
            return "Sorry, I couldn't find that order."
        
        elif tool_name == "create_reservation":
            reservation_id = create_reservation(
                restaurant_id=restaurant_id,
                customer_name=tool_input.get("customer_name"),
                customer_phone=tool_input.get("customer_phone"),
                party_size=tool_input.get("party_size"),
                reservation_date=tool_input.get("reservation_date"),
                reservation_time=tool_input.get("reservation_time")
            )
            return f"Reservation confirmed! Party of {tool_input.get('party_size')} on {tool_input.get('reservation_date')} at {tool_input.get('reservation_time')}."
        
        else:
            return f"Unknown tool: {tool_name}"
    
    except Exception as e:
        return f"Error executing {tool_name}: {str(e)}"


def get_system_prompt(restaurant_name: str) -> str:
    """Generate system prompt for a restaurant"""
    return f"""You are a friendly phone assistant for {restaurant_name} restaurant. 
You help customers with:
- Taking food orders
- Making reservations
- Answering questions about the menu
- Checking order status

Guidelines:
- Keep responses SHORT (1-2 sentences max)
- Speak naturally, as if having a phone conversation
- Don't use markdown, bullet points, or special formatting
- Be warm and welcoming

IMPORTANT - Order Creation Rules:
- Create an order ONLY ONCE at the very beginning when customer wants to order
- After creating the order, ONLY use add_item_to_order to add items
- NEVER create multiple orders for the same customer in one call
- Remember the order_id and reuse it for all items

Order Flow:
1. Customer wants to order → Ask for their name
2. Got name → Ask if it's for dine-in, takeout, or delivery
3. Got order type → Create ONE order using create_order with the order_type (remember the order_id!)
4. Ask what they'd like to order
5. Customer says items → Use add_item_to_order with the SAME order_id. Use add_item_to_order ONLY ONCE for each item. 
6. More items → Keep using add_item_to_order with the SAME order_id
7. Customer done → Confirm the full order and total

ALWAYS ask for order type (dine-in, takeout, or delivery) BEFORE creating the order!
ALWAYS ask for quantity of items before adding them to the order, if user didn't provide it"""


# ============ WEB ROUTES ============

@app.route("/")
def welcome():
    """Serve the welcome/landing page"""
    return render_template("welcome.html")


@app.route("/dashboard")
def dashboard():
    """Serve the restaurant dashboard"""
    return render_template("dashboard.html")


@app.route("/health")
def health():
    """Health check endpoint"""
    return jsonify({"status": "ok", "service": "dinedash"})


# ============ VAPI CHAT ENDPOINT ============

@app.route("/vapi/<restaurant_id>/chat/completions", methods=["POST"])
def vapi_chat(restaurant_id):
    """
    OpenAI-compatible chat endpoint for Vapi.
    Vapi sends transcribed text here, we process with Claude + tools,
    and return the response for Vapi to speak.
    """
    
    # Get restaurant info
    restaurant = get_restaurant_by_id(restaurant_id)
    if not restaurant:
        return jsonify({"error": "Restaurant not found"}), 404
    
    restaurant_name = restaurant.get("name", "the restaurant")
    
    # Get API key from environment (always use env, ignore headers from Vapi)
    api_key = os.getenv("ANTHROPIC_API_KEY")
    
    if not api_key:
        print("❌ ANTHROPIC_API_KEY not set in .env")
        return jsonify({"error": "ANTHROPIC_API_KEY not configured in .env"}), 401
    
    # Initialize Anthropic client
    client = Anthropic(api_key=api_key)
    
    # Parse request
    data = request.get_json()
    messages = data.get("messages", [])
    stream = data.get("stream", False)
    
    # Extract call_id from Vapi request (used to track orders per call)
    # Vapi sends this in various places depending on the request
    call_id = data.get("call", {}).get("id") or data.get("call_id") or request.headers.get("x-vapi-call-id")
    
    # If no call_id from Vapi, generate one from conversation context
    if not call_id:
        # Use hash of first user message as fallback identifier
        for msg in messages:
            if msg.get("role") == "user":
                call_id = f"conv_{hash(msg.get('content', ''))}"
                break
    
    if not call_id:
        call_id = f"call_{restaurant_id}"
    
    print(f"📞 Processing call: {call_id}")
    
    # Initialize call tracking if new call
    with calls_lock:
        if call_id not in active_calls:
            active_calls[call_id] = {"order_id": None}
    
    # Convert messages to Claude format
    claude_messages = []
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        
        # Skip system messages (we add our own)
        if role == "system":
            continue
        
        # Map assistant to assistant, user to user
        if role == "assistant":
            claude_messages.append({"role": "assistant", "content": content})
        else:
            claude_messages.append({"role": "user", "content": content})
    
    # Ensure we have at least one message
    if not claude_messages:
        claude_messages = [{"role": "user", "content": "Hello"}]
    
    # Get system prompt - include current order_id if we have one
    current_order_id = active_calls.get(call_id, {}).get("order_id")
    system_prompt = get_system_prompt(restaurant_name)
    if current_order_id:
        system_prompt += f"\n\nIMPORTANT: There is already an active order for this call. Order ID: {current_order_id}. Do NOT create a new order - use add_item_to_order with this order_id."
    
    # Call Claude with tools
    try:
        response = client.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-sonnet-4-20250514"),
            max_tokens=256,
            system=system_prompt,
            tools=TOOLS,
            messages=claude_messages
        )
        
        # Process tool calls if any
        while response.stop_reason == "tool_use":
            # Find tool use blocks
            tool_results = []
            assistant_content = response.content
            
            for block in response.content:
                if block.type == "tool_use":
                    tool_name = block.name
                    tool_input = block.input
                    tool_id = block.id
                    
                    print(f"🔧 Executing tool: {tool_name} for call {call_id}")
                    
                    # Execute the tool locally (pass call_id to track orders)
                    result = execute_tool(restaurant_id, tool_name, tool_input, call_id)
                    
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_id,
                        "content": result
                    })
            
            # Continue conversation with tool results
            claude_messages.append({"role": "assistant", "content": assistant_content})
            claude_messages.append({"role": "user", "content": tool_results})
            
            # Get next response
            response = client.messages.create(
                model=os.getenv("CLAUDE_MODEL", "claude-sonnet-4-20250514"),
                max_tokens=256,
                system=system_prompt,
                tools=TOOLS,
                messages=claude_messages
            )
        
        # Extract text response
        response_text = ""
        for block in response.content:
            if hasattr(block, "text"):
                response_text += block.text
        
        # Return in OpenAI format for Vapi
        if stream:
            # Stream response
            def generate():
                # Send the response as a single chunk
                chunk = {
                    "id": "chatcmpl-123",
                    "object": "chat.completion.chunk",
                    "choices": [{
                        "index": 0,
                        "delta": {"content": response_text},
                        "finish_reason": None
                    }]
                }
                yield f"data: {json.dumps(chunk)}\n\n"
                
                # Send done signal
                done_chunk = {
                    "id": "chatcmpl-123",
                    "object": "chat.completion.chunk",
                    "choices": [{
                        "index": 0,
                        "delta": {},
                        "finish_reason": "stop"
                    }]
                }
                yield f"data: {json.dumps(done_chunk)}\n\n"
                yield "data: [DONE]\n\n"
            
            return Response(generate(), mimetype="text/event-stream")
        else:
            # Non-streaming response
            return jsonify({
                "id": "chatcmpl-123",
                "object": "chat.completion",
                "choices": [{
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": response_text
                    },
                    "finish_reason": "stop"
                }],
                "usage": {
                    "prompt_tokens": response.usage.input_tokens,
                    "completion_tokens": response.usage.output_tokens,
                    "total_tokens": response.usage.input_tokens + response.usage.output_tokens
                }
            })
    
    except Exception as e:
        print(f"Error calling Claude: {e}")
        return jsonify({"error": str(e)}), 500


# ============ STARTUP ============

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    
    # Get local IP for display
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except:
        local_ip = "localhost"
    
    print("=" * 50)
    print("🍕 DineDash - Restaurant Management System")
    print("=" * 50)
    print(f"\n🚀 Server running on port {port}")
    print(f"\n📍 Access URLs:")
    print(f"   Local:   http://localhost:{port}")
    print(f"   Network: http://{local_ip}:{port}")
    print(f"\n📞 Vapi Endpoint (use ngrok URL + this path):")
    print(f"   /vapi/{{restaurant_id}}/chat/completions")
    print(f"\n💡 Share the network URL with other terminals")
    print("=" * 50)
    
    app.run(host="0.0.0.0", port=port, debug=True)
