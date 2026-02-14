import requests
from bs4 import BeautifulSoup
import time
import mysql.connector
import os
import re
from datetime import datetime
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm
import random

# --- KONFIGURASI ---
load_dotenv()

BATCH_SIZE = 10        
MAX_WORKERS = 20       
SAFETY_DELAY_MIN = 1.0 
SAFETY_DELAY_MAX = 8.0 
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

# --- 1. PARSING SEASON & DATA (FITUR BARU V27) ---
def extract_season_from_text(text):
    # Cari pola: "Seasons : Fall 2016"
    match = re.search(r'Seasons\s*:\s*([a-zA-Z]+\s+\d{4})', text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return None

def clean_text(text): 
    return " ".join(text.split()) if text else "N/A"

def extract_synopsis_smart(soup):
    try:
        candidates = soup.find_all('div', class_=re.compile(r'(lex|sinop|content|entry-content)'))
        for div in candidates:
            if len(div.get_text()) > 100: 
                text = ""
                for p in div.find_all('p'):
                    p_text = p.get_text(strip=True)
                    if not p_text: continue
                    # Filter kata-kata sampah
                    if any(x in p_text.lower() for x in ['download', 'penerjemah', 'credit', 'link', 'batch']): break
                    text += p_text + " "
                if len(text) > 50: return clean_text(text)
    except: pass
    
    # Fallback ke meta tag
    meta = soup.find('meta', property='og:description')
    if meta: return clean_text(meta.get('content'))
    return "Belum ada sinopsis"

def extract_data_v27(soup, url):
    data = {'title': 'Unknown', 'japanese': '', 'score': 'N/A', 'status': 'Unknown', 
            'released': '', 'total_ep': 0, 'duration': '', 'type': '', 
            'synopsis': '', 'genre_list': [], 'url': url, 'cover': None, 
            'posted_on': None, 'season': None}
    
    # Ambil Judul
    h1 = soup.find('h1', class_='jdlz') or soup.find('h1') or soup.find('title')
    if h1: data['title'] = clean_text(h1.text.replace('Subtitle Indonesia', '').replace('Batch', ''))

    # Ambil Cover
    try:
        content_area = soup.find('div', class_=re.compile(r'(content|post|entry)'))
        if content_area:
            img = content_area.find('img')
            if img: data['cover'] = img.get('src')
    except: pass

    # Ambil Tanggal Post
    try:
        whole_text = soup.get_text()
        match = re.search(r'on\s+(\d{1,2}\s+[A-Za-z]+,\s+\d{4})', whole_text)
        if match: data['posted_on'] = datetime.strptime(match.group(1), '%d %B, %Y').strftime('%Y-%m-%d')
    except: pass

    # Ambil Sinopsis & Season
    data['synopsis'] = extract_synopsis_smart(soup)
    data['season'] = extract_season_from_text(data['synopsis']) # Auto Season!

    # Ambil Info Detail (Score, Genre, dll)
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
    return data

# --- 2. SCOUT (SNIPER) ---
def check_page_validity(page_num):
    url = f"https://kusonime.com/page/{page_num}/"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        if resp.status_code == 404: return False
        if resp.url != url: return False
        soup = BeautifulSoup(resp.text, 'lxml')
        if not soup.find_all('div', class_='kover'): return False
        return True
    except: return False

def get_true_last_page():
    print("🔭 [SNIPER V27] Mencari ujung dunia...")
    low, high, last_valid = 1, 2000, 1
    while low <= high:
        mid = (low + high) // 2
        print(f"   📍 Cek Halaman {mid}...", end="\r")
        if check_page_validity(mid):
            last_valid = mid
            low = mid + 1
        else:
            high = mid - 1
    print(f"\n✅ Ujung dunia: Halaman {last_valid}")
    return last_valid

# --- 3. WORKER ---
def process_page_task(page_num):
    time.sleep(random.uniform(SAFETY_DELAY_MIN, SAFETY_DELAY_MAX))
    conn = None
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
    except Exception as e: return f"DB_FAIL: {e}"

    url = "https://kusonime.com/" if page_num == 1 else f"https://kusonime.com/page/{page_num}/"
    
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        if resp.status_code != 200: return "ERR_CONN"
        soup = BeautifulSoup(resp.text, 'lxml')
        posts = soup.find_all('div', class_='kover')
        
        count_new, count_upd = 0, 0

        for p in posts:
            a_tag = p.find('a', href=True)
            if not a_tag: continue
            anime_url = a_tag['href']
            
            try:
                d_resp = requests.get(anime_url, headers=HEADERS, timeout=20)
                if d_resp.status_code == 200:
                    d_soup = BeautifulSoup(d_resp.text, 'lxml')
                    data = extract_data_v27(d_soup, anime_url)
                    
                    cursor.execute("SELECT id FROM animes WHERE url_link = %s", (data['url'],))
                    exist = cursor.fetchone()
                    anime_id = None
                    
                    if exist:
                        anime_id = exist[0]
                        # UPDATE: Termasuk update kolom 'season'
                        cursor.execute("""UPDATE animes SET title=%s, score=%s, status=%s, total_episode=%s, 
                                          synopsis=%s, cover_url=%s, posted_on=%s, season=%s, last_updated=NOW() WHERE id=%s""", 
                                       (data['title'], data['score'], data['status'], data['total_ep'], 
                                        data['synopsis'], data['cover'], data['posted_on'], data['season'], anime_id))
                        count_upd += 1
                    else:
                        # INSERT: Termasuk kolom 'season'
                        cursor.execute("""INSERT INTO animes (title, japanese_title, score, status, release_date, 
                                          total_episode, duration, type, synopsis, url_link, cover_url, posted_on, season) 
                                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""", 
                                       (data['title'], data['japanese'], data['score'], data['status'], 
                                        data['released'], data['total_ep'], data['duration'], data['type'], 
                                        data['synopsis'], data['url'], data['cover'], data['posted_on'], data['season']))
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
                                except:
                                    cursor.execute("SELECT id FROM genres WHERE name = %s", (g,))
                                    g_id = cursor.fetchone()[0]
                            cursor.execute("INSERT IGNORE INTO anime_genres (anime_id, genre_id) VALUES (%s, %s)", (anime_id, g_id))
                    
                    conn.commit()

            except Exception: pass
            
        return f"OK ({count_new} New, {count_upd} Upd)"

    except Exception as e: return f"ERR: {e}"
    finally:
        if conn: conn.close()

# --- 4. COMMANDER ---
def main():
    print(f"=== COMMANDER V27: FINAL SEASON UPDATER ===")
    start_page = 1
    if os.path.exists(STATE_FILE):
        try: start_page = int(open(STATE_FILE).read().strip())
        except: pass

    total_pages = get_true_last_page()
    
    for batch_start in range(start_page, total_pages + 1, BATCH_SIZE):
        batch_end = min(batch_start + BATCH_SIZE - 1, total_pages)
        current_pages = list(range(batch_start, batch_end + 1))
        
        print(f"\n🚀 [BATCH] Halaman {batch_start} - {batch_end}")
        
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_page = {executor.submit(process_page_task, p): p for p in current_pages}
            for future in tqdm(as_completed(future_to_page), total=len(current_pages)):
                pass # Bar jalan
        
        with open(STATE_FILE, 'w') as f: f.write(str(batch_end + 1))
        time.sleep(3) # Istirahat antar batch

    print("\n=== MISI SELESAI KOMANDAN! ===")
    if os.path.exists(STATE_FILE): os.remove(STATE_FILE)

if __name__ == "__main__":
    main()