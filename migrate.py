import mysql.connector
import os
from dotenv import load_dotenv

load_dotenv()

print("=== FRESH MIGRATE V27: AUTO-CREATE DATABASE & TABLES ===")
print("⚠️ PERINGATAN: Database lama (jika ada) akan dihancurkan & dibuat ulang! ⚠️")
print(f"🎯 Target Database: {os.getenv('DB_NAME')}")

confirm = input("Ketik 'LANJUT' untuk mengeksekusi: ")
if confirm != "LANJUT":
    print("Operasi dibatalkan.")
    exit()

try:
    # 1. KONEKSI KE SERVER (TANPA MEMILIH DATABASE DULU)
    print("\n[1/4] Menghubungkan ke MySQL Server...")
    conn = mysql.connector.connect(
        host=os.getenv("DB_HOST"), 
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD")
        # Perhatikan: Kita TIDAK memasukkan parameter 'database' di sini
    )
    cursor = conn.cursor()
    
    db_name = os.getenv("DB_NAME")

    # 2. BUAT DATABASE (JIKA BELUM ADA)
    print(f"[2/4] Mempersiapkan Database '{db_name}'...")
    # Hapus database lama biar benar-benar bersih (Opsional, tapi biar fresh)
    cursor.execute(f"DROP DATABASE IF EXISTS {db_name}")
    # Buat baru
    cursor.execute(f"CREATE DATABASE {db_name}")
    print(f"-> Database '{db_name}' berhasil dibuat/reset.")

    # 3. PILIH DATABASE
    conn.database = db_name
    print(f"-> Terhubung ke '{db_name}'.")

    # 4. BUAT STRUKTUR TABEL (V27 COMPATIBLE)
    print("\n[3/4] Membuat struktur tabel (V27)...")
    
    # Tabel Animes (LENGKAP DENGAN SEASON)
    sql_anime = """
    CREATE TABLE animes (
        id INT AUTO_INCREMENT PRIMARY KEY,
        title VARCHAR(255) NOT NULL,
        japanese_title VARCHAR(255),
        score VARCHAR(50),
        status VARCHAR(50),
        release_date VARCHAR(100),
        total_episode INT DEFAULT 0,
        duration VARCHAR(100),
        type VARCHAR(50),
        synopsis TEXT,
        url_link VARCHAR(255) UNIQUE NOT NULL,
        cover_url VARCHAR(255),
        posted_on DATE,
        season VARCHAR(100), 
        last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        INDEX (status),
        INDEX (posted_on),
        INDEX (season)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """
    
    # Tabel Genres
    sql_genres = """
    CREATE TABLE genres (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(50) UNIQUE NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """

    # Tabel Pivot
    sql_pivot = """
    CREATE TABLE anime_genres (
        anime_id INT NOT NULL,
        genre_id INT NOT NULL,
        PRIMARY KEY (anime_id, genre_id),
        FOREIGN KEY (anime_id) REFERENCES animes(id) ON DELETE CASCADE,
        FOREIGN KEY (genre_id) REFERENCES genres(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """

    cursor.execute(sql_anime)
    print("-> Tabel 'animes' dibuat.")
    
    cursor.execute(sql_genres)
    print("-> Tabel 'genres' dibuat.")
    
    cursor.execute(sql_pivot)
    print("-> Tabel 'anime_genres' dibuat.")

    # COMMIT
    conn.commit()
    print("\n✅ [SUKSES] Database siap! Silakan jalankan Scraper V27.")

except Exception as e:
    print(f"\n❌ [ERROR] {e}")
finally:
    if 'conn' in locals() and conn.is_connected():
        conn.close()