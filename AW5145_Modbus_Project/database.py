import sqlite3
conn=sqlite3.connect("logs/aw5145.db")
cur=conn.cursor()
cur.execute("""CREATE TABLE IF NOT EXISTS readings(
id INTEGER PRIMARY KEY,
timestamp TEXT,
temperature REAL,
humidity REAL
)""")
conn.commit()
conn.close()
