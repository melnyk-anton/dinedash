# 🍕 DineDash

AI-Powered Restaurant Management System with voice ordering and multi-terminal sync.

## Features

- 📞 **Voice Ordering** - AI phone assistant takes orders via Vapi + Claude + ElevenLabs
- 🖥️ **Multi-Terminal Sync** - All computers see the same orders in real-time
- 🔗 **Party Code System** - Easy setup with shareable codes
- 🌐 **MongoDB Atlas** - Cloud database for instant sync
- 📋 **Order Management** - Track orders from new → cooking → ready → complete
- 📅 **Reservations** - Book and manage table reservations
- 🍽️ **Menu Management** - Add, edit, remove menu items

## Quick Start

### 1. Prerequisites

- Python 3.8+
- MongoDB Atlas account (free tier works)
- Vapi account (for voice features)
- Anthropic API key (for AI)

### 2. Setup MongoDB Atlas

1. Go to [MongoDB Atlas](https://cloud.mongodb.com)
2. Create a free cluster
3. Click "Connect" → "Drivers" → Copy connection string
4. Replace `<password>` with your password

### 3. Install & Run

```bash
# Extract and enter directory
cd dinedash

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env and add your MONGODB_URI ANTHROPIC_API_KEY and VAPI_API_KEY

# Run server
python server.py
hgrok http 8000
```

### 4. Create Your Restaurant

1. Open http://localhost:8000
2. Click "Create Restaurant"
3. Enter restaurant name and ngrok URL
4. Get your **Party Code** (e.g., `ABC123`)

### 5. Connect Other Terminals

On other computers in your network:

1. Open browser to `http://[host-ip]:8000`
   (The IP is shown when you start the server)
2. Click "Join with Code"
3. Enter the Party Code
4. You're connected! All terminals now show the same data.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     MongoDB Atlas                           │
│                   (Cloud Database)                          │
└─────────────────────────────────────────────────────────────┘
                            ▲
                            │
        ┌───────────────────┼───────────────────┐
        │                   │                   │
        ▼                   ▼                   ▼
┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│  Terminal 1  │   │  Terminal 2  │   │  Terminal 3  │
│   (Host)     │   │  (Kitchen)   │   │  (Cashier)   │
│              │   │              │   │              │
│ Party Code:  │   │ Joins with   │   │ Joins with   │
│  ABC123      │   │   ABC123     │   │   ABC123     │
└──────────────┘   └──────────────┘   └──────────────┘
        │
        ▼
┌──────────────┐
│    Vapi      │
│ (Phone Line) │
│ AI Voice     │
└──────────────┘
```

## Project Structure

```
dinedash/
├── server.py           # Main Flask server
├── database.py         # MongoDB operations
├── api_routes.py       # REST API endpoints
├── requirements.txt    # Python dependencies
├── .env.example        # Environment template
└── templates/
    ├── welcome.html    # Create/Join restaurant page
    └── dashboard.html  # Order management dashboard
```

## API Endpoints

### Restaurant
- `POST /api/restaurant/create` - Create new restaurant
- `GET /api/restaurant/join/<code>` - Join with party code

### Menu
- `GET /api/menu` - Get menu items
- `POST /api/menu` - Add menu item
- `PUT /api/menu/<id>` - Update menu item
- `DELETE /api/menu/<id>` - Delete menu item

### Orders
- `GET /api/orders` - Get all orders
- `POST /api/orders` - Create order
- `POST /api/orders/<id>/items` - Add item to order
- `PUT /api/orders/<id>/status` - Update order status

### Reservations
- `GET /api/reservations` - Get reservations
- `POST /api/reservations` - Create reservation
- `PUT /api/reservations/<id>/cancel` - Cancel reservation

## Hackathon Tracks

This project is built for:

- **ElevenLabs Track** - Voice synthesis for phone ordering
- **MongoDB Track** - Cloud database for multi-terminal sync

## License

MIT
