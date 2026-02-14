import requests
from bs4 import BeautifulSoup
import mysql.connector
import os
from dotenv import load_dotenv

load_dotenv()

# --- CONFIG ---
DB_CONFIG = {
    'host': os.getenv("DB_HOST"), 'user': os.getenv("DB_USER"),
    'password': os.getenv("DB_PASSWORD"), 'database': os.getenv("DB_NAME")
}

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
}

# --- LOGIKA SNIPER SCOUT (Sama seperti V25) ---
def check_page_validity(page_num):
    url = f"https://kusonime.com/page/{page_num}/"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        # Cek 404, Redirect, atau Konten Kosong
        if resp.status_code == 404: return False
        if resp.url != url: return False # Terlempar ke home/page lain
        
        soup = BeautifulSoup(resp.text, 'lxml')
        if not soup.find_all('div', class_='kover'): return False
        
        return True
    except: return False

def get_true_total_pages():
    print("🔭 [AUDITOR] Melakukan Binary Search untuk mencari total halaman asli...")
    low = 1
    high = 2000 # Asumsi batas atas
    last_known_valid = 1

    while low <= high:
        mid = (low + high) // 2
        print(f"   📍 Mengecek Halaman {mid}...", end="\r")
        
        if check_page_validity(mid):
            last_known_valid = mid
            low = mid + 1 # Coba cari yang lebih besar
        else:
            high = mid - 1 # Coba cari yang lebih kecil
            
    print(f"\n✅ [AUDITOR] Halaman Terakhir Ditemukan: {last_known_valid}")
    return last_known_valid

def get_db_stats():
    print("\n🗄️  [DATABASE] Mengaudit MySQL Anda...")
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM animes")
        total_rows = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM animes WHERE status LIKE '%Completed%'")
        completed = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM animes WHERE status LIKE '%Ongoing%'")
        ongoing = cursor.fetchone()[0]
        
        # Cek Duplikat URL (Indikator kesehatan DB)
        cursor.execute("SELECT COUNT(url_link) - COUNT(DISTINCT url_link) FROM animes")
        duplicates = cursor.fetchone()[0]
        
        print(f"   -> Total Anime      : {total_rows}")
        print(f"   -> Status Completed : {completed}")
        print(f"   -> Status Ongoing   : {ongoing}")
        print(f"   -> Link Duplikat    : {duplicates} (Harus 0)")
        
        return total_rows, duplicates

    except Exception as e:
        print(f"❌ DB Error: {e}")
        return 0, 0
    finally:
        if 'conn' in locals() and conn.is_connected(): conn.close()

def main():
    print("=== SMART AUDITOR V2 ===")
    
    # 1. Cari Total Halaman (Real)
    real_pages = get_true_total_pages()
    
    # 2. Hitung Rata-rata Anime per Halaman (Sampling Halaman 1)
    try:
        resp = requests.get("https://kusonime.com/", headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, 'lxml')
        anime_per_page = len(soup.find_all('div', class_='kover'))
    except: anime_per_page = 0
    
    if anime_per_page == 0:
        print("❌ Gagal mengambil sampel halaman 1.")
        return

    # 3. Hitung Estimasi Total
    # (Total Halaman - 1) * Anime/Page + (Sisa di Halaman Terakhir)
    # Tapi estimasi kasar (Total * Anime/Page) sudah cukup akurat
    web_est = real_pages * anime_per_page
    
    print(f"\n📊 DATA WEBSITE:")
    print(f"   -> Total Halaman: {real_pages}")
    print(f"   -> Anime/Halaman: ~{anime_per_page}")
    print(f"   -> Estimasi Total: {web_est} Anime")
    
    # 4. Bandingkan dengan DB
    db_count, db_dupes = get_db_stats()
    
    print("\n=== KESIMPULAN AUDITOR ===")
    print(f"1. Website (Estimasi): {web_est}")
    print(f"2. Database (Real)   : {db_count}")
    
    selisih = web_est - db_count
    persen = (selisih / web_est) * 100
    print(f"3. Selisih           : {selisih} ({persen:.2f}%)")
    
    if abs(persen) < 5: # Toleransi 5%
        print("\n✅ STATUS: DATA SEHAT & VALID")
        print("   Selisih kecil wajar karena halaman terakhir biasanya tidak penuh.")
    else:
        print("\n⚠️ STATUS: CEK LAGI")
        print("   Selisih > 5%. Mungkin ada halaman yang gagal terscrape.")

if __name__ == "__main__":
    main()