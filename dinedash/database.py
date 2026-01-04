"""
Database models for Restaurant Order Management System
Using MongoDB Atlas for cloud storage and multi-terminal sync
"""

import os
import random
import string
from datetime import datetime
from typing import Optional, List
from pymongo import MongoClient
from bson import ObjectId
from dotenv import load_dotenv

load_dotenv()

# MongoDB connection
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
DB_NAME = os.getenv("DB_NAME", "dinedash")

client = None
db = None


def get_db():
    """Get database connection (singleton)"""
    global client, db
    if db is None:
        client = MongoClient(MONGODB_URI)
        db = client[DB_NAME]
        # Create indexes for performance
        db.restaurants.create_index("party_code", unique=True)
        db.menu_items.create_index("restaurant_id")
        db.orders.create_index([("restaurant_id", 1), ("created_at", -1)])
        db.reservations.create_index([("restaurant_id", 1), ("reservation_date", 1)])
    return db


def generate_party_code() -> str:
    """Generate a unique 6-character party code"""
    while True:
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
        # Check if code already exists
        if not get_db().restaurants.find_one({"party_code": code}):
            return code


# ============ RESTAURANT OPERATIONS ============

def create_restaurant(name: str, owner_ip: str = None) -> dict:
    """Create a new restaurant and return its details"""
    db = get_db()
    
    party_code = generate_party_code()
    
    restaurant = {
        "name": name,
        "party_code": party_code,
        "owner_ip": owner_ip,
        "vapi_phone_number": None,
        "vapi_assistant_id": None,
        "created_at": datetime.utcnow(),
        "settings": {
            "currency": "USD",
            "tax_rate": 0
        }
    }
    
    result = db.restaurants.insert_one(restaurant)
    restaurant["_id"] = result.inserted_id
    
    # Add default menu items
    add_default_menu_items(str(result.inserted_id))
    
    return restaurant


def get_restaurant_by_code(party_code: str) -> Optional[dict]:
    """Get restaurant by party code"""
    db = get_db()
    return db.restaurants.find_one({"party_code": party_code.upper()})


def get_restaurant_by_id(restaurant_id: str) -> Optional[dict]:
    """Get restaurant by ID"""
    db = get_db()
    return db.restaurants.find_one({"_id": ObjectId(restaurant_id)})


def update_restaurant_vapi(restaurant_id: str, phone_number: str, assistant_id: str) -> bool:
    """Update restaurant's Vapi details"""
    db = get_db()
    result = db.restaurants.update_one(
        {"_id": ObjectId(restaurant_id)},
        {"$set": {
            "vapi_phone_number": phone_number,
            "vapi_assistant_id": assistant_id
        }}
    )
    return result.modified_count > 0


def add_default_menu_items(restaurant_id: str):
    """Add sample menu items for a new restaurant"""
    db = get_db()
    
    default_items = [
        # Appetizers
        {"name": "Garlic Bread", "description": "Crispy bread with garlic butter", "price": 5.99, "category": "appetizers"},
        {"name": "Caesar Salad", "description": "Fresh romaine with caesar dressing", "price": 8.99, "category": "appetizers"},
        {"name": "Soup of the Day", "description": "Ask server for today's selection", "price": 6.99, "category": "appetizers"},
        {"name": "Mozzarella Sticks", "description": "Fried mozzarella with marinara", "price": 7.99, "category": "appetizers"},
        
        # Main Courses
        {"name": "Margherita Pizza", "description": "Classic tomato, mozzarella, basil", "price": 14.99, "category": "main"},
        {"name": "Pepperoni Pizza", "description": "Pepperoni with mozzarella", "price": 16.99, "category": "main"},
        {"name": "Spaghetti Bolognese", "description": "Pasta with meat sauce", "price": 13.99, "category": "main"},
        {"name": "Grilled Salmon", "description": "Atlantic salmon with vegetables", "price": 22.99, "category": "main"},
        {"name": "Chicken Parmesan", "description": "Breaded chicken with marinara", "price": 17.99, "category": "main"},
        {"name": "Beef Burger", "description": "Angus beef with fries", "price": 15.99, "category": "main"},
        {"name": "Vegetarian Pasta", "description": "Penne with seasonal vegetables", "price": 12.99, "category": "main"},
        
        # Drinks
        {"name": "Coca-Cola", "description": "330ml can", "price": 2.99, "category": "drinks"},
        {"name": "Sprite", "description": "330ml can", "price": 2.99, "category": "drinks"},
        {"name": "Orange Juice", "description": "Fresh squeezed", "price": 3.99, "category": "drinks"},
        {"name": "Coffee", "description": "Freshly brewed", "price": 2.49, "category": "drinks"},
        {"name": "Iced Tea", "description": "House made", "price": 2.99, "category": "drinks"},
        
        # Desserts
        {"name": "Tiramisu", "description": "Classic Italian dessert", "price": 7.99, "category": "desserts"},
        {"name": "Chocolate Cake", "description": "Rich chocolate layer cake", "price": 6.99, "category": "desserts"},
        {"name": "Ice Cream", "description": "Three scoops, choice of flavor", "price": 5.99, "category": "desserts"},
    ]
    
    for item in default_items:
        item["restaurant_id"] = restaurant_id
        item["available"] = True
        item["created_at"] = datetime.utcnow()
    
    db.menu_items.insert_many(default_items)


# ============ MENU OPERATIONS ============

def get_menu(restaurant_id: str, category: Optional[str] = None) -> List[dict]:
    """Get all menu items for a restaurant, optionally filtered by category"""
    db = get_db()
    
    query = {"restaurant_id": restaurant_id, "available": True}
    if category:
        query["category"] = category
    
    items = list(db.menu_items.find(query))
    # Convert ObjectId to string for JSON serialization
    for item in items:
        item["id"] = str(item["_id"])
        del item["_id"]
    return items


def get_menu_item(restaurant_id: str, item_id: str) -> Optional[dict]:
    """Get a specific menu item by ID"""
    db = get_db()
    item = db.menu_items.find_one({
        "_id": ObjectId(item_id),
        "restaurant_id": restaurant_id
    })
    if item:
        item["id"] = str(item["_id"])
        del item["_id"]
    return item


def get_menu_item_by_name(restaurant_id: str, name: str) -> Optional[dict]:
    """Get a menu item by name (case-insensitive partial match)"""
    db = get_db()
    item = db.menu_items.find_one({
        "restaurant_id": restaurant_id,
        "name": {"$regex": name, "$options": "i"},
        "available": True
    })
    if item:
        item["id"] = str(item["_id"])
        del item["_id"]
    return item


def create_menu_item(restaurant_id: str, name: str, price: float, category: str, description: str = "") -> str:
    """Create a new menu item"""
    db = get_db()
    
    item = {
        "restaurant_id": restaurant_id,
        "name": name,
        "description": description,
        "price": price,
        "category": category,
        "available": True,
        "created_at": datetime.utcnow()
    }
    
    result = db.menu_items.insert_one(item)
    return str(result.inserted_id)


def update_menu_item(restaurant_id: str, item_id: str, updates: dict) -> bool:
    """Update a menu item"""
    db = get_db()
    
    # Remove fields that shouldn't be updated directly
    updates.pop("_id", None)
    updates.pop("id", None)
    updates.pop("restaurant_id", None)
    
    result = db.menu_items.update_one(
        {"_id": ObjectId(item_id), "restaurant_id": restaurant_id},
        {"$set": updates}
    )
    return result.modified_count > 0


def delete_menu_item(restaurant_id: str, item_id: str) -> bool:
    """Delete a menu item"""
    db = get_db()
    result = db.menu_items.delete_one({
        "_id": ObjectId(item_id),
        "restaurant_id": restaurant_id
    })
    return result.deleted_count > 0


def update_menu_item_availability(restaurant_id: str, item_id: str, available: bool) -> bool:
    """Update menu item availability"""
    return update_menu_item(restaurant_id, item_id, {"available": available})


# ============ ORDER OPERATIONS ============

def create_order(restaurant_id: str, customer_name: str, customer_phone: str = None,
                 order_type: str = "dine-in", table_number: int = None,
                 notes: str = None) -> str:
    """Create a new order and return its ID"""
    db = get_db()
    
    order = {
        "restaurant_id": restaurant_id,
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "order_type": order_type,
        "table_number": table_number,
        "status": "pending",
        "items": [],
        "total_amount": 0,
        "notes": notes,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    }
    
    result = db.orders.insert_one(order)
    return str(result.inserted_id)


def add_item_to_order(restaurant_id: str, order_id: str, menu_item_id: str,
                      quantity: int = 1, special_instructions: str = None) -> bool:
    """Add an item to an order"""
    db = get_db()
    
    # Get menu item details
    menu_item = get_menu_item(restaurant_id, menu_item_id)
    if not menu_item:
        return False
    
    order_item = {
        "menu_item_id": menu_item_id,
        "item_name": menu_item["name"],
        "quantity": quantity,
        "price_at_order": menu_item["price"],
        "special_instructions": special_instructions
    }
    
    # Add item and update total
    result = db.orders.update_one(
        {"_id": ObjectId(order_id), "restaurant_id": restaurant_id},
        {
            "$push": {"items": order_item},
            "$inc": {"total_amount": menu_item["price"] * quantity},
            "$set": {"updated_at": datetime.utcnow()}
        }
    )
    
    return result.modified_count > 0


def remove_item_from_order(restaurant_id: str, order_id: str, menu_item_id: str) -> bool:
    """Remove an item from an order"""
    db = get_db()
    
    # Get current order to find the item
    order = get_order(restaurant_id, order_id)
    if not order:
        return False
    
    item_to_remove = None
    for item in order.get("items", []):
        if item["menu_item_id"] == menu_item_id:
            item_to_remove = item
            break
    
    if not item_to_remove:
        return False
    
    amount_to_subtract = item_to_remove["price_at_order"] * item_to_remove["quantity"]
    
    result = db.orders.update_one(
        {"_id": ObjectId(order_id), "restaurant_id": restaurant_id},
        {
            "$pull": {"items": {"menu_item_id": menu_item_id}},
            "$inc": {"total_amount": -amount_to_subtract},
            "$set": {"updated_at": datetime.utcnow()}
        }
    )
    
    return result.modified_count > 0


def get_order(restaurant_id: str, order_id: str) -> Optional[dict]:
    """Get order details"""
    db = get_db()
    order = db.orders.find_one({
        "_id": ObjectId(order_id),
        "restaurant_id": restaurant_id
    })
    if order:
        order["id"] = str(order["_id"])
        del order["_id"]
    return order


def get_orders(restaurant_id: str, status: Optional[str] = None, limit: int = 50) -> List[dict]:
    """Get all orders for a restaurant, optionally filtered by status"""
    db = get_db()
    
    query = {"restaurant_id": restaurant_id}
    if status:
        query["status"] = status
    
    orders = list(db.orders.find(query).sort("created_at", -1).limit(limit))
    
    for order in orders:
        order["id"] = str(order["_id"])
        del order["_id"]
    
    return orders


def update_order_status(restaurant_id: str, order_id: str, status: str) -> bool:
    """Update order status"""
    valid_statuses = ['pending', 'preparing', 'ready', 'completed', 'cancelled']
    if status not in valid_statuses:
        return False
    
    db = get_db()
    result = db.orders.update_one(
        {"_id": ObjectId(order_id), "restaurant_id": restaurant_id},
        {"$set": {"status": status, "updated_at": datetime.utcnow()}}
    )
    return result.modified_count > 0


def get_orders_by_phone(restaurant_id: str, phone: str) -> List[dict]:
    """Get orders by customer phone number"""
    db = get_db()
    orders = list(db.orders.find({
        "restaurant_id": restaurant_id,
        "customer_phone": phone
    }).sort("created_at", -1))
    
    for order in orders:
        order["id"] = str(order["_id"])
        del order["_id"]
    
    return orders


# ============ RESERVATION OPERATIONS ============

def create_reservation(restaurant_id: str, customer_name: str, customer_phone: str,
                       party_size: int, reservation_date: str,
                       reservation_time: str, notes: str = None) -> str:
    """Create a new reservation"""
    db = get_db()
    
    reservation = {
        "restaurant_id": restaurant_id,
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "party_size": party_size,
        "reservation_date": reservation_date,
        "reservation_time": reservation_time,
        "status": "confirmed",
        "notes": notes,
        "created_at": datetime.utcnow()
    }
    
    result = db.reservations.insert_one(reservation)
    return str(result.inserted_id)


def get_reservations(restaurant_id: str, date: Optional[str] = None) -> List[dict]:
    """Get reservations, optionally filtered by date"""
    db = get_db()
    
    query = {"restaurant_id": restaurant_id, "status": {"$ne": "cancelled"}}
    if date:
        query["reservation_date"] = date
    
    reservations = list(db.reservations.find(query).sort([
        ("reservation_date", 1),
        ("reservation_time", 1)
    ]))
    
    for res in reservations:
        res["id"] = str(res["_id"])
        del res["_id"]
    
    return reservations


def cancel_reservation(restaurant_id: str, reservation_id: str) -> bool:
    """Cancel a reservation"""
    db = get_db()
    result = db.reservations.update_one(
        {"_id": ObjectId(reservation_id), "restaurant_id": restaurant_id},
        {"$set": {"status": "cancelled"}}
    )
    return result.modified_count > 0


def get_reservations_by_phone(restaurant_id: str, phone: str) -> List[dict]:
    """Get reservations by customer phone"""
    db = get_db()
    reservations = list(db.reservations.find({
        "restaurant_id": restaurant_id,
        "customer_phone": phone,
        "status": {"$ne": "cancelled"}
    }).sort("reservation_date", 1))
    
    for res in reservations:
        res["id"] = str(res["_id"])
        del res["_id"]
    
    return reservations


# Test connection
if __name__ == "__main__":
    try:
        db = get_db()
        print("✅ Connected to MongoDB")
        print(f"   Database: {DB_NAME}")
        print(f"   Collections: {db.list_collection_names()}")
    except Exception as e:
        print(f"❌ MongoDB connection failed: {e}")
