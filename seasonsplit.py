import mysql.connector
import os
import re
from dotenv import load_dotenv
from tqdm import tqdm

load_dotenv()

# Konfigurasi Database
DB_CONFIG = {
    'host': os.getenv("DB_HOST"),
    'user': os.getenv("DB_USER"),
    'password': os.getenv("DB_PASSWORD"),
    'database': os.getenv("DB_NAME")
}

def migrate():
    print("=== OPERASI BEDAH DATABASE: SEASON MIGRATION ===")
    
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()

    # 1. Tambah Kolom 'season' jika belum ada
    print("🛠️  Memeriksa struktur tabel...")
    try:
        cursor.execute("ALTER TABLE animes ADD COLUMN season VARCHAR(50) DEFAULT NULL")
        print("✅ Kolom 'season' berhasil dibuat.")
    except mysql.connector.Error as err:
        if err.errno == 1060: # Error 1060: Duplicate column name (artinya sudah ada)
            print("ℹ️  Kolom 'season' sudah ada. Lanjut...")
        else:
            print(f"❌ Error SQL: {err}")
            return

    # 2. Ambil semua data sinopsis
    print("📥 Mengambil data sinopsis...")
    cursor.execute("SELECT id, synopsis FROM animes")
    rows = cursor.fetchall() # Ambil semua (4800 baris)
    
    updates = []
    
    # 3. Regex Pattern (Pencabut Teks)
    # Mencari pola: "Seasons : Fall 2016" atau "Seasons: Winter 2024"
    pattern = re.compile(r'Seasons\s*:\s*([a-zA-Z]+\s+\d{4})', re.IGNORECASE)

    print(f"🔍 Memproses {len(rows)} anime...")
    
    for row in tqdm(rows, unit="anime"):
        anime_id = row[0]
        synopsis = row[1]
        
        if not synopsis: continue

        match = pattern.search(synopsis)
        if match:
            season_str = match.group(1).strip() # Contoh: "Fall 2016"
            updates.append((season_str, anime_id))

    # 4. Eksekusi Update Massal
    if updates:
        print(f"💾 Menyimpan {len(updates)} data season ke database...")
        # Kita pakai executemany biar ngebut
        sql = "UPDATE animes SET season = %s WHERE id = %s"
        cursor.executemany(sql, updates)
        conn.commit()
        print(f"✅ SUKSES! {len(updates)} anime sekarang punya label Season.")
    else:
        print("⚠️ Tidak ada data season yang ditemukan di sinopsis.")

    conn.close()

if __name__ == "__main__":
    migrate()