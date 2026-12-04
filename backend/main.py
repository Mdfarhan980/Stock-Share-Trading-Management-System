from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import sqlite3
import datetime
import random
import os
import time

# Use Indian Standard Time for timestamps (Vercel servers run in UTC)
os.environ["TZ"] = "IST-5:30"
if hasattr(time, "tzset"):
    time.tzset()

app = FastAPI(title="STMS - Stock/Share Trading Management System API", version="1.3")

# Allow the frontend (any *.vercel.app domain) and local testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5500", "http://127.0.0.1:5500"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# On Vercel only /tmp is writable. Locally, stms.db is used.
DB_PATH = "/tmp/stms.db" if os.environ.get("VERCEL") else "stms.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS account (
        id INTEGER PRIMARY KEY,
        user_id TEXT,
        name TEXT,
        kyc_status TEXT,
        demat_id TEXT,
        balance REAL
    );
    CREATE TABLE IF NOT EXISTS stocks (
        symbol TEXT PRIMARY KEY,
        name TEXT,
        exchange TEXT,
        price REAL,
        prev_close REAL,
        in_watchlist INTEGER
    );
    CREATE TABLE IF NOT EXISTS holdings (
        symbol TEXT PRIMARY KEY,
        quantity INTEGER,
        avg_price REAL
    );
    CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY,
        symbol TEXT,
        side TEXT,
        order_type TEXT,
        quantity INTEGER,
        price REAL,
        status TEXT,
        timestamp TEXT
    );
    CREATE TABLE IF NOT EXISTS fund_transactions (
        txn_id TEXT PRIMARY KEY,
        txn_type TEXT,
        amount REAL,
        reference TEXT,
        status TEXT,
        timestamp TEXT
    );
    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message TEXT,
        level TEXT,
        timestamp TEXT
    );
    """)
    cur.execute("SELECT COUNT(*) FROM account")
    if cur.fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO account VALUES (1, 'USR-2026-001', 'Demo User', 'VERIFIED', 'IN300214-88492011', 250000.00)"
        )
        initial_stocks = [
            ("RELIANCE", "Reliance Industries Ltd.", "NSE", 2945.50, 2910.00, 1),
            ("TCS", "Tata Consultancy Services Ltd.", "NSE", 4120.75, 4150.00, 1),
            ("INFY", "Infosys Ltd.", "NSE", 1865.20, 1840.00, 1),
            ("HDFCBANK", "HDFC Bank Ltd.", "NSE", 1710.40, 1695.00, 1),
            ("ICICIBANK", "ICICI Bank Ltd.", "NSE", 1285.60, 1272.10, 0),
            ("TATAMOTORS", "Tata Motors Ltd.", "BSE", 985.30, 1002.00, 1),
            ("BHARTIARTL", "Bharti Airtel Ltd.", "NSE", 1640.80, 1625.00, 0),
            ("SBIN", "State Bank of India", "NSE", 832.15, 825.00, 0),
        ]
        cur.executemany("INSERT INTO stocks VALUES (?, ?, ?, ?, ?, ?)", initial_stocks)
        cur.executemany(
            "INSERT INTO holdings VALUES (?, ?, ?)",
            [
                ("RELIANCE", 15, 2820.00),
                ("TCS", 10, 3980.50),
                ("INFY", 25, 1790.00),
            ],
        )
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            "INSERT INTO notifications (message, level, timestamp) VALUES (?, ?, ?)",
            ("Welcome to STMS! Session active and KYC Verified.", "info", now),
        )
    conn.commit()
    conn.close()


init_db()


class OrderCreate(BaseModel):
    symbol: str
    side: str          # BUY or SELL
    order_type: str    # MARKET or LIMIT
    quantity: int
    limit_price: Optional[float] = None


class OrderModify(BaseModel):
    quantity: int
    limit_price: float


class FundRequest(BaseModel):
    txn_type: str      # DEPOSIT or WITHDRAW
    amount: float
    reference: str


def add_notification(cur, msg: str, level: str = "success"):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur.execute("INSERT INTO notifications (message, level, timestamp) VALUES (?, ?, ?)", (msg, level, now))


@app.get("/")
def root():
    return {"status": "ok", "service": "STMS FastAPI Backend"}


@app.get("/api")
def api_root():
    return {"status": "ok", "service": "STMS FastAPI Backend"}


def _build_greeting():
    conn = get_db()
    acc = dict(conn.execute("SELECT * FROM account WHERE id = 1").fetchone())
    conn.close()
    hour = datetime.datetime.now().hour
    salutation = "Good Morning" if hour < 12 else ("Good Afternoon" if hour < 17 else "Good Evening")
    return {
        "greeting": f"{salutation}! Welcome to Stock/Share Trading Management System (STMS).",
        "market_status": "OPEN (NSE / BSE)",
        # Only non-personal info is exposed
        "account": {"kyc_status": acc["kyc_status"]},
    }


# FR-1: Greetings
@app.get("/api/greeting")
def get_greeting():
    return _build_greeting()


@app.get("/greeting")
def get_greeting_alias():
    return _build_greeting()


# FR-4: Market Data & Watchlist
@app.get("/api/market")
def get_market(q: Optional[str] = None, tick: bool = False):
    conn = get_db()
    cur = conn.cursor()
    if tick:
        rows = cur.execute("SELECT symbol, price FROM stocks").fetchall()
        for r in rows:
            delta = round(r["price"] * random.uniform(-0.006, 0.006), 2)
            new_p = max(10.0, round(r["price"] + delta, 2))
            cur.execute("UPDATE stocks SET price = ? WHERE symbol = ?", (new_p, r["symbol"]))
        conn.commit()
    if q:
        like = f"%{q.upper()}%"
        stocks = [dict(r) for r in cur.execute(
            "SELECT * FROM stocks WHERE symbol LIKE ? OR UPPER(name) LIKE ?", (like, like)
        ).fetchall()]
    else:
        stocks = [dict(r) for r in cur.execute("SELECT * FROM stocks").fetchall()]
    conn.close()
    return {"stocks": stocks}


@app.post("/api/watchlist/{symbol}")
def toggle_watchlist(symbol: str):
    conn = get_db()
    cur = conn.cursor()
    row = cur.execute("SELECT in_watchlist FROM stocks WHERE symbol = ?", (symbol.upper(),)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Unknown stock symbol.")
    new_val = 0 if row["in_watchlist"] == 1 else 1
    cur.execute("UPDATE stocks SET in_watchlist = ? WHERE symbol = ?", (new_val, symbol.upper()))
    add_notification(cur, f"{symbol.upper()} {'added to' if new_val else 'removed from'} watchlist.", "info")
    conn.commit()
    conn.close()
    return {"symbol": symbol.upper(), "in_watchlist": bool(new_val)}


# FR-3: Buy / Sell Order Placement, Modification & Cancellation
@app.get("/api/orders")
def list_orders():
    conn = get_db()
    orders = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY timestamp DESC").fetchall()]
    conn.close()
    return {"orders": orders}


@app.post("/api/orders")
def place_order(order: OrderCreate):
    symbol = order.symbol.upper()
    side = order.side.upper()
    otype = order.order_type.upper()
    if order.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be greater than zero.")
    if side not in ("BUY", "SELL") or otype not in ("MARKET", "LIMIT"):
        raise HTTPException(status_code=400, detail="Invalid order side or order type.")

    conn = get_db()
    cur = conn.cursor()
    acc = cur.execute("SELECT * FROM account WHERE id = 1").fetchone()
    if acc["kyc_status"] != "VERIFIED":
        conn.close()
        raise HTTPException(status_code=403, detail="Account KYC incomplete; trading restricted.")

    stock = cur.execute("SELECT * FROM stocks WHERE symbol = ?", (symbol,)).fetchone()
    if not stock:
        conn.close()
        raise HTTPException(status_code=404, detail="Invalid stock symbol.")

    exec_price = stock["price"] if otype == "MARKET" else (order.limit_price or 0.0)
    if exec_price <= 0:
        conn.close()
        raise HTTPException(status_code=400, detail="Limit price must be greater than zero.")

    total_value = round(exec_price * order.quantity, 2)
    brokerage = round(min(20.0, total_value * 0.0003), 2)

    if side == "BUY":
        required = total_value + brokerage
        if acc["balance"] < required:
            conn.close()
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient funds. Required ₹{required:,.2f}, Available ₹{acc['balance']:,.2f}.",
            )
    else:
        hold = cur.execute("SELECT * FROM holdings WHERE symbol = ?", (symbol,)).fetchone()
        if not hold or hold["quantity"] < order.quantity:
            conn.close()
            raise HTTPException(status_code=400, detail=f"Insufficient holdings for {symbol} to sell.")

    should_execute = (
        (otype == "MARKET")
        or (side == "BUY" and exec_price >= stock["price"])
        or (side == "SELL" and exec_price <= stock["price"])
    )
    status = "EXECUTED" if should_execute else "PENDING"
    order_id = f"ORD-{random.randint(100000, 999999)}"
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if should_execute:
        if side == "BUY":
            new_bal = round(acc["balance"] - (total_value + brokerage), 2)
            cur.execute("UPDATE account SET balance = ? WHERE id = 1", (new_bal,))
            hold = cur.execute("SELECT * FROM holdings WHERE symbol = ?", (symbol,)).fetchone()
            if hold:
                new_qty = hold["quantity"] + order.quantity
                new_avg = round(((hold["quantity"] * hold["avg_price"]) + total_value) / new_qty, 2)
                cur.execute("UPDATE holdings SET quantity = ?, avg_price = ? WHERE symbol = ?", (new_qty, new_avg, symbol))
            else:
                cur.execute("INSERT INTO holdings VALUES (?, ?, ?)", (symbol, order.quantity, exec_price))
        else:
            new_bal = round(acc["balance"] + (total_value - brokerage), 2)
            cur.execute("UPDATE account SET balance = ? WHERE id = 1", (new_bal,))
            hold = cur.execute("SELECT * FROM holdings WHERE symbol = ?", (symbol,)).fetchone()
            rem_qty = hold["quantity"] - order.quantity
            if rem_qty == 0:
                cur.execute("DELETE FROM holdings WHERE symbol = ?", (symbol,))
            else:
                cur.execute("UPDATE holdings SET quantity = ? WHERE symbol = ?", (rem_qty, symbol))

    cur.execute(
        "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (order_id, symbol, side, otype, order.quantity, exec_price, status, now),
    )
    add_notification(
        cur,
        f"Order {order_id} ({side} {order.quantity} {symbol} @ ₹{exec_price:.2f}) — {status}.",
        "success" if status == "EXECUTED" else "info",
    )
    conn.commit()
    conn.close()
    return {"order_id": order_id, "status": status, "price": exec_price, "brokerage": brokerage}


@app.put("/api/orders/{order_id}")
def modify_order(order_id: str, mod: OrderModify):
    conn = get_db()
    cur = conn.cursor()
    ord_row = cur.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if not ord_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Order not found.")
    if ord_row["status"] != "PENDING":
        conn.close()
        raise HTTPException(status_code=400, detail="Only PENDING orders can be modified.")
    if mod.quantity <= 0 or mod.limit_price <= 0:
        conn.close()
        raise HTTPException(status_code=400, detail="Invalid quantity or price.")
    cur.execute("UPDATE orders SET quantity = ?, price = ? WHERE order_id = ?", (mod.quantity, mod.limit_price, order_id))
    add_notification(cur, f"Pending order {order_id} modified to Qty {mod.quantity} @ ₹{mod.limit_price:.2f}.", "info")
    conn.commit()
    conn.close()
    return {"order_id": order_id, "status": "MODIFIED"}


@app.delete("/api/orders/{order_id}")
def cancel_order(order_id: str):
    conn = get_db()
    cur = conn.cursor()
    ord_row = cur.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if not ord_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Order not found.")
    if ord_row["status"] != "PENDING":
        conn.close()
        raise HTTPException(status_code=400, detail="Only PENDING orders can be cancelled.")
    cur.execute("UPDATE orders SET status = 'CANCELLED' WHERE order_id = ?", (order_id,))
    add_notification(cur, f"Pending order {order_id} has been CANCELLED.", "warning")
    conn.commit()
    conn.close()
    return {"order_id": order_id, "status": "CANCELLED"}


# FR-5: Portfolio Management
@app.get("/api/portfolio")
def get_portfolio():
    conn = get_db()
    rows = conn.execute("""
        SELECT h.symbol, s.name, h.quantity, h.avg_price, s.price AS current_price
        FROM holdings h
        JOIN stocks s ON h.symbol = s.symbol
    """).fetchall()
    acc = dict(conn.execute("SELECT * FROM account WHERE id = 1").fetchone())
    conn.close()

    items = []
    total_invested = 0.0
    total_current = 0.0
    for r in rows:
        inv = round(r["quantity"] * r["avg_price"], 2)
        cur_val = round(r["quantity"] * r["current_price"], 2)
        pnl = round(cur_val - inv, 2)
        pnl_pct = round((pnl / inv) * 100, 2) if inv > 0 else 0.0
        total_invested += inv
        total_current += cur_val
        items.append({
            "symbol": r["symbol"],
            "name": r["name"],
            "quantity": r["quantity"],
            "avg_price": r["avg_price"],
            "current_price": r["current_price"],
            "invested": inv,
            "current_value": cur_val,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
        })

    total_pnl = round(total_current - total_invested, 2)
    return {
        "holdings": items,
        "summary": {
            "total_invested": round(total_invested, 2),
            "current_value": round(total_current, 2),
            "total_pnl": total_pnl,
            "available_funds": acc["balance"],
        },
    }


# FR-6: Fund Management
@app.get("/api/funds")
def get_funds():
    conn = get_db()
    acc = dict(conn.execute("SELECT * FROM account WHERE id = 1").fetchone())
    txns = [dict(r) for r in conn.execute("SELECT * FROM fund_transactions ORDER BY timestamp DESC").fetchall()]
    conn.close()
    return {"balance": acc["balance"], "transactions": txns}


@app.post("/api/funds")
def process_fund(req: FundRequest):
    ttype = req.txn_type.upper()
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="Transaction amount must be positive.")
    if ttype not in ("DEPOSIT", "WITHDRAW"):
        raise HTTPException(status_code=400, detail="Invalid transaction type.")

    conn = get_db()
    cur = conn.cursor()
    acc = cur.execute("SELECT * FROM account WHERE id = 1").fetchone()
    bal = acc["balance"]

    if ttype == "WITHDRAW" and req.amount > bal:
        conn.close()
        raise HTTPException(status_code=400, detail="Insufficient eligible balance for withdrawal.")

    new_bal = round(bal + req.amount, 2) if ttype == "DEPOSIT" else round(bal - req.amount, 2)
    cur.execute("UPDATE account SET balance = ? WHERE id = 1", (new_bal,))
    txn_id = f"TXN-{random.randint(100000, 999999)}"
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur.execute(
        "INSERT INTO fund_transactions VALUES (?, ?, ?, ?, 'CONFIRMED', ?)",
        (txn_id, ttype, req.amount, req.reference or "UPI/NEFT-GATEWAY", now),
    )
    add_notification(cur, f"Fund {ttype} of ₹{req.amount:,.2f} confirmed ({txn_id}).", "success")
    conn.commit()
    conn.close()
    return {"txn_id": txn_id, "status": "CONFIRMED", "balance": new_bal}


# FR-8: Notifications
@app.get("/api/notifications")
def get_notifications():
    conn = get_db()
    notes = [dict(r) for r in conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 12").fetchall()]
    conn.close()
    return {"notifications": notes}
