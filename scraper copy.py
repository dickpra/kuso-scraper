import requests
from bs4 import BeautifulSoup
import time
import mysql.connector
import os
import re
from datetime import datetime
from dotenv import load_dotenv
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import random

# --- KONFIGURASI KOMANDAN ---
load_dotenv()

# PENTING: Pengaturan Pasukan
BATCH_SIZE = 10        # Jumlah halaman yang diproses serentak (Bisa set 50 kalau berani)
MAX_WORKERS = 20       # Jumlah thread CPU (Samakan dengan BATCH_SIZE atau lebih)

# PENTING: Pengaman Anti-Banned (Jeda Acak)
# Worker akan menunggu antara X sampai Y detik sebelum request.
# Semakin banyak worker, semakin besar angka ini harus diset.
SAFETY_DELAY_MIN = 1.0 
SAFETY_DELAY_MAX = 5.0 

STATE_FILE = "batch_state.txt"

DB_CONFIG = {
    'host': os.getenv("DB_HOST"),
    'user': os.getenv("DB_USER"),
    'password': os.getenv("DB_PASSWORD"),
    'database': os.getenv("DB_NAME"),
    'autocommit': False 
}

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Connection': 'keep-alive'
}

# --- 1. FITUR SNIPER SCOUT (PEMETA JALAN PINTAR) ---
def check_page_validity(page_num):
    """
    Fungsi mata-mata: Mengecek apakah halaman X beneran ada.
    Return True jika ada, False jika 404/Redirect/Kosong.
    """
    url = f"https://kusonime.com/page/{page_num}/"
    try:
        # allow_redirects=True agar kita tau kalau dilempar balik ke home
        resp = requests.get(url, headers=HEADERS, timeout=10)
        
        # 1. Cek Status Code
        if resp.status_code == 404: 
            return False
        
        # 2. Cek Redirect (Jebakan Kusonime)
        # Kalau kita minta hal 1000, tapi url yang didapat hal 489 (atau home), berarti 1000 GAK ADA.
        if resp.url != url:
            return False
            
        # 3. Cek Konten Kosong (Jaga-jaga)
        soup = BeautifulSoup(resp.text, 'lxml')
        if not soup.find_all('div', class_='kover'):
            return False
            
        return True # Halaman Valid!
    except:
        return False # Anggap error koneksi sebagai gak ada dulu

def get_true_last_page():
    print("🔭 [SNIPER SCOUT] Memulai operasi pencarian ujung dunia...")
    print("🔭 Strategi: Binary Search (Tebak-tebakan Cepat)")
    
    # Range Pencarian (1 sampai 2000 halaman)
    # Kita asumsi kusonime gak mungkin lebih dari 2000 page dalam waktu dekat
    low = 1
    high = 2000 
    last_known_valid = 1

    # Loop Binary Search
    while low <= high:
        mid = (low + high) // 2
        print(f"   📍 Mengecek Halaman {mid}...", end="\r")
        
        if check_page_validity(mid):
            # Jika Halaman {mid} ADA, berarti ujungnya masih di KANAN (Lebih besar)
            # Simpan angka ini, lalu coba cari yang lebih besar lagi
            last_known_valid = mid
            low = mid + 1
        else:
            # Jika Halaman {mid} GAK ADA, berarti ujungnya ada di KIRI (Lebih kecil)
            high = mid - 1
            
    print(f"\n✅ [SNIPER SCOUT] Misi Sukses! Ujung dunia ditemukan di Halaman {last_known_valid}.")
    return last_known_valid

# --- 2. ADAPTIVE PARSER (V21 ENGINE) ---
def clean_text(text): return " ".join(text.split()) if text else "N/A"

def extract_synopsis_smart(soup):
    try:
        candidates = soup.find_all('div', class_=re.compile(r'(lex|sinop|content|entry-content)'))
        for div in candidates:
            if len(div.get_text()) > 100: 
                text = ""
                for p in div.find_all('p'):
                    p_text = p.get_text(strip=True)
                    if not p_text: continue
                    if any(x in p_text.lower() for x in ['download', 'penerjemah', 'credit', 'link', 'batch']): break
                    text += p_text + " "
                if len(text) > 50: return clean_text(text)
    except: pass
    meta = soup.find('meta', property='og:description')
    if meta: return clean_text(meta.get('content'))
    return "Belum ada sinopsis"

def extract_data_adaptive(soup, url):
    data = {'title': 'Unknown', 'japanese': '', 'score': 'N/A', 'status': 'Unknown', 
            'released': '', 'total_ep': 0, 'duration': '', 'type': '', 
            'synopsis': '', 'genre_list': [], 'url': url, 'cover': None, 'posted_on': None}
    
    h1 = soup.find('h1', class_='jdlz') or soup.find('h1') or soup.find('title')
    if h1: data['title'] = clean_text(h1.text.replace('Subtitle Indonesia', '').replace('Batch', ''))

    try:
        content_area = soup.find('div', class_=re.compile(r'(content|post|entry)'))
        if content_area:
            img = content_area.find('img')
            if img: data['cover'] = img.get('src')
    except: pass

    try:
        whole_text = soup.get_text()
        match = re.search(r'on\s+(\d{1,2}\s+[A-Za-z]+,\s+\d{4})', whole_text)
        if match: data['posted_on'] = datetime.strptime(match.group(1), '%d %B, %Y').strftime('%Y-%m-%d')
    except: pass

    tags = soup.find_all(['p', 'li', 'div'])
    for tag in tags:
        txt = tag.get_text(strip=True)
        if ":" in txt and len(txt) < 200: 
            parts = txt.split(":", 1)
            key = parts[0].strip().lower()
            val = parts[1].strip()
            
            if 'score' in key or 'rating' in key: data['score'] = val
            elif 'status' in key: data['status'] = val
            elif 'release' in key: data['released'] = val
            elif 'episode' in key:
                nums = re.findall(r'\d+', val)
                data['total_ep'] = int(nums[0]) if nums else 0
            elif 'genre' in key:
                data['genre_list'] = [x.strip() for x in val.split(',')]
    data['synopsis'] = extract_synopsis_smart(soup)
    return data

# --- 3. THE SOLDIER (WORKER) ---
def process_page_task(page_num):
    # === FITUR PENGAMAN (JEDA ACAK) ===
    # Ini yang membuat 50 Worker aman. Mereka tidak request serentak.
    # Ada yang nunggu 1 detik, ada yang 4 detik.
    sleep_time = random.uniform(SAFETY_DELAY_MIN, SAFETY_DELAY_MAX)
    time.sleep(sleep_time) 
    
    conn = None
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
    except Exception as e:
        return f"DB_FAIL: {e}"

    url = "https://kusonime.com/" if page_num == 1 else f"https://kusonime.com/page/{page_num}/"
    
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        
        # Validasi Halaman
        if resp.status_code == 404: return "PAGE_404"
        if resp.status_code == 403: return "IP_BANNED" # Bahaya
        if resp.url != url: return "REDIRECT" # Halaman habis/dialihkan

        soup = BeautifulSoup(resp.text, 'lxml')
        posts = soup.find_all('div', class_='kover')
        
        if not posts: return "EMPTY"

        count_new = 0
        count_upd = 0

        for p in posts:
            a_tag = p.find('a', href=True)
            if not a_tag: continue
            anime_url = a_tag['href']
            
            try:
                # Request Detail
                d_resp = requests.get(anime_url, headers=HEADERS, timeout=20)
                if d_resp.status_code == 200:
                    d_soup = BeautifulSoup(d_resp.text, 'lxml')
                    data = extract_data_adaptive(d_soup, anime_url)
                    
                    # === LOGIC UPSERT (Update or Insert) ===
                    cursor.execute("SELECT id FROM animes WHERE url_link = %s", (data['url'],))
                    exist = cursor.fetchone()
                    anime_id = None
                    
                    if exist:
                        anime_id = exist[0]
                        # UPDATE: Penting untuk BD / Re-upload
                        cursor.execute("""UPDATE animes SET title=%s, score=%s, status=%s, total_episode=%s, 
                                          synopsis=%s, cover_url=%s, posted_on=%s, last_updated=NOW() WHERE id=%s""", 
                                       (data['title'], data['score'], data['status'], data['total_ep'], 
                                        data['synopsis'], data['cover'], data['posted_on'], anime_id))
                        count_upd += 1
                    else:
                        # INSERT: Anime Baru
                        cursor.execute("""INSERT INTO animes (title, japanese_title, score, status, release_date, 
                                          total_episode, duration, type, synopsis, url_link, cover_url, posted_on) 
                                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""", 
                                       (data['title'], data['japanese'], data['score'], data['status'], 
                                        data['released'], data['total_ep'], data['duration'], data['type'], 
                                        data['synopsis'], data['url'], data['cover'], data['posted_on']))
                        anime_id = cursor.lastrowid
                        count_new += 1
                    
                    # Genre Handling
                    if data['genre_list'] and anime_id:
                        cursor.execute("DELETE FROM anime_genres WHERE anime_id = %s", (anime_id,))
                        for g in data['genre_list']:
                            cursor.execute("SELECT id FROM genres WHERE name = %s", (g,))
                            res = cursor.fetchone()
                            if res: g_id = res[0]
                            else:
                                try:
                                    cursor.execute("INSERT INTO genres (name) VALUES (%s)", (g,))
                                    g_id = cursor.lastrowid
                                except: # Race condition
                                    cursor.execute("SELECT id FROM genres WHERE name = %s", (g,))
                                    g_id = cursor.fetchone()[0]
                            cursor.execute("INSERT IGNORE INTO anime_genres (anime_id, genre_id) VALUES (%s, %s)", (anime_id, g_id))
                    
                    conn.commit()

            except Exception: pass
            
        return f"OK ({count_new} New, {count_upd} Upd)"

    except Exception as e:
        return f"ERR: {e}"
    finally:
        if conn: conn.close()

# --- 4. THE COMMANDER ---
def main():
    print(f"=== COMMANDER V24: STRATEGIC BATCH SCRAPER ===")
    print(f"⚔️  Workers/Batch : {BATCH_SIZE}")
    print(f"🛡️  Safety Delay  : {SAFETY_DELAY_MIN}s - {SAFETY_DELAY_MAX}s (Random)")
    
    # 1. Load Checkpoint
    start_page = 1
    if os.path.exists(STATE_FILE):
        try: start_page = int(open(STATE_FILE).read().strip())
        except: pass
        print(f"📂 Checkpoint ditemukan: Melanjutkan dari Batch Halaman {start_page}")

    # 2. Scout Report
    total_pages = get_true_last_page()
    print(f"🎯 Target Total: {total_pages} Halaman")
    
    if start_page > total_pages:
        print("✅ Semua halaman sudah selesai! (Start Page > Total Page)")
        return

    # 3. Batch Loop
    # Kita loop per BATCH_SIZE (misal 1, 51, 101...)
    for batch_start in range(start_page, total_pages + 1, BATCH_SIZE):
        
        batch_end = min(batch_start + BATCH_SIZE - 1, total_pages)
        current_pages = list(range(batch_start, batch_end + 1))
        
        print(f"\n🚀 [BATCH] Halaman {batch_start} - {batch_end} ({len(current_pages)} Hal)")
        
        # --- PARALLEL EXECUTION (MULTITASKING) ---
        batch_results = []
        start_time = time.time()
        
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            # Kirim semua pasukan sekaligus!
            future_to_page = {executor.submit(process_page_task, p): p for p in current_pages}
            
            # Tunggu semua selesai (Barrier)
            for future in tqdm(as_completed(future_to_page), total=len(current_pages), unit="page", desc="Progress"):
                page = future_to_page[future]
                try:
                    res = future.result()
                    batch_results.append(res)
                    # Cek banned
                    if "IP_BANNED" in res:
                        print(f"\n❌ [BAHAYA] IP Terdeteksi Banned di Halaman {page}!")
                        print("🛑 MENGHENTIKAN OPERASI UNTUK KEAMANAN.")
                        return 
                except Exception as e:
                    batch_results.append(f"CRASH: {e}")

        duration = time.time() - start_time
        print(f"✅ Batch Selesai dalam {duration:.2f} detik.")
        
        # 4. Save State (Checkpoint)
        # Kita simpan halaman TERAKHIR yang sukses + 1 (untuk start berikutnya)
        next_start = batch_end + 1
        with open(STATE_FILE, 'w') as f: f.write(str(next_start))
        
        # 5. Cooling Down (Penting!)
        # Istirahat 2-5 detik sebelum batch berikutnya
        print("☕ Istirahat pendinginan mesin...")
        time.sleep(3)

    print("\n=== MISI SELESAI KOMANDAN! SEMUA WILAYAH TERKUASAI. ===")
    # Hapus state file kalau sudah selesai total
    if os.path.exists(STATE_FILE): os.remove(STATE_FILE)

if __name__ == "__main__":
    main()