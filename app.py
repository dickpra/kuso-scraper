from flask import Flask, render_template, jsonify, request
import mysql.connector
import os
from dotenv import load_dotenv

# Load konfigurasi database dari .env
load_dotenv()

app = Flask(__name__)

# --- KONEKSI DATABASE ---
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME")
    )

# --- ROUTE HALAMAN UTAMA ---
@app.route('/')
def index():
    return render_template('index.html')

# --- API: AMBIL DAFTAR SEASON (UNTUK DROPDOWN) ---
@app.route('/api/seasons')
def api_seasons():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Ambil data mentah (Nama Season & Jumlahnya)
        # Kita hapus ORDER BY di SQL, biar Python yang kerja
        query = """
            SELECT season, COUNT(*) as count 
            FROM animes 
            WHERE season IS NOT NULL AND season != ''
            GROUP BY season 
        """
        cursor.execute(query)
        results = cursor.fetchall()

        # 2. Logika Sorting Python (The Magic)
        # Urutan prioritas musim (Fall paling akhir di tahun itu, Winter paling awal)
        # Tapi saat diurutkan DESC (Terbaru), Fall harus di atas Winter.
        season_weight = {
            'Winter': 1,
            'Spring': 2,
            'Summer': 3,
            'Fall': 4
        }

        def get_sort_key(item):
            s_text = item['season'].strip() # Contoh: "Fall 2024"
            parts = s_text.split()
            
            # Jika formatnya benar "Musim Tahun" (Contoh: "Winter 2024")
            if len(parts) >= 2 and parts[-1].isdigit():
                season_name = parts[0]
                year = int(parts[-1])
                
                # Ambil bobot musim, default 0 jika typo
                weight = season_weight.get(season_name, 0)
                
                # Kembalikan tuple (Tahun, Bobot)
                return (year, weight)
            
            # Jika format aneh (misal cuma "Unknown"), taruh paling bawah (tahun 0)
            return (0, 0)

        # 3. Lakukan Sorting
        # reverse=True artinya dari Tahun Gede ke Kecil (2026 -> 1990)
        results.sort(key=get_sort_key, reverse=True)

        return jsonify(results)

    except Exception as e:
        return jsonify({'error': str(e)})
    finally:
        conn.close()

# --- API: AMBIL DAFTAR GENRE (UNTUK DROPDOWN) ---
@app.route('/api/genres')
def api_genres():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        # Ambil genre dan hitung jumlah animenya
        cursor.execute("""
            SELECT g.id, g.name, COUNT(ag.anime_id) as count 
            FROM genres g 
            JOIN anime_genres ag ON g.id = ag.genre_id 
            GROUP BY g.id 
            ORDER BY g.name ASC
        """)
        return jsonify(cursor.fetchall())
    except Exception as e:
        return jsonify({'error': str(e)})
    finally:
        conn.close()

# --- API UTAMA: AMBIL DATA ANIME (FILTER & SORTING) ---
@app.route('/api/animes')
def api_animes():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Ambil Parameter dari Frontend
    page = int(request.args.get('page', 1))
    search = request.args.get('search', '')
    genre_id = request.args.get('genre', '')
    season = request.args.get('season', '')
    sort_mode = request.args.get('sort', 'latest') # 'latest', 'rating', 'hybrid'
    
    limit = 24
    offset = (page - 1) * limit

    try:
        # Query Dasar
        # Kita pakai DISTINCT karena kalau ada banyak genre, barisnya bisa dobel
        query = """
            SELECT DISTINCT a.*,
            (
                SELECT GROUP_CONCAT(g.name SEPARATOR ', ') 
                FROM anime_genres ag 
                JOIN genres g ON ag.genre_id = g.id 
                WHERE ag.anime_id = a.id
            ) as genre_string
            FROM animes a 
        """
        params = []
        
        # Join ke tabel genre jika filter genre aktif
        if genre_id:
            query += "JOIN anime_genres ag ON a.id = ag.anime_id "
        
        query += "WHERE 1=1 " # Trik agar gampang nambah AND
        
        # 1. Filter Genre
        if genre_id:
            query += "AND ag.genre_id = %s "
            params.append(genre_id)
        
        # 2. Filter Season (Kolom Baru)
        if season:
            query += "AND a.season = %s "
            params.append(season)
            
        # 3. Filter Search (Judul ATAU Sinopsis)
        if search:
            query += "AND (a.title LIKE %s OR a.synopsis LIKE %s) "
            params.append(f"%{search}%")
            params.append(f"%{search}%")

        # --- LOGIKA SORTING CANGGIH ---
        if sort_mode == 'rating':
            # MODE 1: ⭐ Legenda (Rating Tertinggi Sepanjang Masa)
            # CAST mengubah string "8.50" menjadi angka 8.50 agar urutannya benar
            query += "ORDER BY CAST(a.score AS DECIMAL(4,2)) DESC "
            
        elif sort_mode == 'hybrid':
            # MODE 2: 🔥 Hot New (King of The Year)
            # Logika: Kelompokkan per TAHUN, lalu Rating Tertinggi ke Terendah.
            # Jadi anime sampah tahun ini akan kalah dengan anime bagus tahun ini.
            # Tapi anime bagus tahun lalu tetap ada di bawah anime tahun ini.
            query += "ORDER BY YEAR(a.posted_on) DESC, CAST(a.score AS DECIMAL(4,2)) DESC "
            
        else:
            # MODE 3: 📅 Terbaru (Default - Murni Tanggal Update)
            query += "ORDER BY a.posted_on DESC "

        # Pagination Limit
        query += "LIMIT %s OFFSET %s"
        params.extend([limit, offset])

        cursor.execute(query, params)
        animes = cursor.fetchall()
        
        # Post-Processing Data sebelum dikirim ke Frontend
        for anime in animes:
            # Handle gambar kosong
            if not anime['cover_url']: 
                anime['cover_url'] = 'https://via.placeholder.com/300x400?text=No+Image'
            
            # Deteksi apakah ini versi BD (Blu-ray)?
            # Cek judulnya, ada kata "bd" gak?
            anime['is_bd'] = 'bd' in anime['title'].lower()

        return jsonify(animes)

    except Exception as e:
        return jsonify({'error': str(e)})
    finally:
        conn.close()

if __name__ == '__main__':
    # Jalankan server Flask
    app.run(debug=True, port=5000)