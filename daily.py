import requests
from bs4 import BeautifulSoup
import time
import mysql.connector
import os
import re
from datetime import datetime
from dotenv import load_dotenv

# --- CONFIG ---
load_dotenv()
MAX_PAGES_LIMIT = 15       # Batas aman (jaga-jaga kalau logika stop error)
STOP_AFTER_EMPTY_PAGES = 2 # Jika 2 halaman berturut-turut tidak ada anime BARU, berhenti.

DB_CONFIG = {
    'host': os.getenv("DB_HOST"), 'user': os.getenv("DB_USER"),
    'password': os.getenv("DB_PASSWORD"), 'database': os.getenv("DB_NAME")
}

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Connection': 'keep-alive'
}

# --- PARSER (SAMA DENGAN V24) ---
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

# --- WORKER UTAMA ---
def process_daily_update():
    print("=== DAILY PATROL V26 (Cek Update Harian) ===")
    
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()
    
    consecutive_no_updates = 0
    total_new = 0
    total_updated = 0
    
    # Loop Halaman 1 sampai Limit
    for page_num in range(1, MAX_PAGES_LIMIT + 1):
        print(f"\n🔍 Memeriksa Halaman {page_num}...", end=" ")
        
        url = "https://kusonime.com/" if page_num == 1 else f"https://kusonime.com/page/{page_num}/"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            if resp.status_code != 200:
                print("❌ Gagal Akses. Skip.")
                continue
            
            soup = BeautifulSoup(resp.text, 'lxml')
            posts = soup.find_all('div', class_='kover')
            
            if not posts:
                print("❌ Halaman Kosong. Berhenti.")
                break
            
            page_new_count = 0
            page_upd_count = 0
            
            for p in posts:
                a_tag = p.find('a', href=True)
                if not a_tag: continue
                anime_url = a_tag['href']
                
                # Cek DB Dulu (Hemat Request)
                # Kita cek apakah URL ini sudah ada?
                cursor.execute("SELECT id, title FROM animes WHERE url_link = %s", (anime_url,))
                exist = cursor.fetchone()
                
                # Jika sudah ada, kita tetap cek detailnya UNTUK UPDATE (siapa tau BD)
                # Tapi kalau ini hanya re-scan biasa, kita anggap "Old Data"
                is_new_item = False
                
                if not exist:
                    is_new_item = True
                
                # Download Detail
                try:
                    d_resp = requests.get(anime_url, headers=HEADERS, timeout=15)
                    if d_resp.status_code == 200:
                        d_soup = BeautifulSoup(d_resp.text, 'lxml')
                        data = extract_data_adaptive(d_soup, anime_url)
                        
                        anime_id = None
                        if exist:
                            # UPDATE (Data Lama, Update Info)
                            anime_id = exist[0]
                            cursor.execute("""UPDATE animes SET title=%s, score=%s, status=%s, total_episode=%s, 
                                              synopsis=%s, cover_url=%s, posted_on=%s, last_updated=NOW() WHERE id=%s""", 
                                           (data['title'], data['score'], data['status'], data['total_ep'], 
                                            data['synopsis'], data['cover'], data['posted_on'], anime_id))
                            page_upd_count += 1
                        else:
                            # INSERT (Data Baru!)
                            cursor.execute("""INSERT INTO animes (title, japanese_title, score, status, release_date, 
                                              total_episode, duration, type, synopsis, url_link, cover_url, posted_on) 
                                              VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""", 
                                           (data['title'], data['japanese'], data['score'], data['status'], 
                                            data['released'], data['total_ep'], data['duration'], data['type'], 
                                            data['synopsis'], data['url'], data['cover'], data['posted_on']))
                            anime_id = cursor.lastrowid
                            page_new_count += 1
                        
                        # Genre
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
                                    except:
                                        cursor.execute("SELECT id FROM genres WHERE name = %s", (g,))
                                        g_id = cursor.fetchone()[0]
                                cursor.execute("INSERT IGNORE INTO anime_genres (anime_id, genre_id) VALUES (%s, %s)", (anime_id, g_id))
                        
                        conn.commit()
                except Exception: pass
            
            print(f"✅ Selesai ({page_new_count} Baru, {page_upd_count} Update)")
            
            total_new += page_new_count
            total_updated += page_upd_count
            
            # --- LOGIC STOP PINTAR ---
            if page_new_count == 0:
                consecutive_no_updates += 1
                print(f"   ⚠️ Halaman ini tidak ada barang baru ({consecutive_no_updates}/{STOP_AFTER_EMPTY_PAGES})")
            else:
                consecutive_no_updates = 0 # Reset kalau ketemu barang baru
            
            if consecutive_no_updates >= STOP_AFTER_EMPTY_PAGES:
                print(f"\n🛑 STOP! Sudah {STOP_AFTER_EMPTY_PAGES} halaman berturut-turut tidak ada anime baru.")
                print("   Asumsi: Semua halaman berikutnya adalah data lama.")
                break

        except Exception as e:
            print(f"❌ Error Halaman {page_num}: {e}")

    conn.close()
    print("\n=== LAPORAN HARIAN SELESAI ===")
    print(f"✨ Total Anime Baru Masuk : {total_new}")
    print(f"📝 Total Anime Diupdate   : {total_updated}")

if __name__ == "__main__":
    process_daily_update()