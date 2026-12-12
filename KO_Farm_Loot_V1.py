import os, sys, re, time, sqlite3, threading, queue, json, difflib
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog

try:
    import mss
    from PIL import Image, ImageOps, ImageEnhance, ImageTk
    import pytesseract
    from pytesseract import Output
except ImportError as e:
    raise SystemExit('Eksik paket. Geliştirme için: pip install mss pillow pytesseract\n' + str(e))

APP_NAME = 'KO Farm & Loot Tracker'
DEFAULT_ITEMS = [
    'Raptor', 'Iron Bow', 'Blessed Upgrade Scroll',
    'Blessed Enchant Scroll (MAGIC)', 'Blessed Enchant Scroll (HP)',
    'Blessed Enchant Scroll (STR)', 'Blessed Enchant Scroll (DEX)',
    'Blessed Enchant Scroll (INT)', 'Potion of Soul', 'Mirage Dagger',
    'Shard', 'Iron Impact'
]
BASE = Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'KOFarmLootTracker'
DB_PATH = BASE / 'farm.db'
SHOT_DIR = BASE / 'Screenshots'

# OCR setup: packaged builds use a private Tesseract + tessdata folder.
# pytesseract parses config differently on Windows. Pass the tessdata path
# through the environment; quoting it in config creates a literal trailing quote.
OCR_CONFIG = '--oem 3 --psm 6'
if getattr(sys, 'frozen', False):
    bundle = Path(getattr(sys, '_MEIPASS'))
    tess_root = bundle / 'Tesseract-OCR'
    tess = tess_root / 'tesseract.exe'
    tessdata = tess_root / 'tessdata'
    traineddata = tessdata / 'eng.traineddata'
    if not tess.is_file():
        raise RuntimeError('EXE paketinde Tesseract bulunamadi: ' + str(tess))
    if not traineddata.is_file() or traineddata.stat().st_size < 100000:
        raise RuntimeError('EXE paketinde eng.traineddata eksik/bozuk: ' + str(traineddata))
    # Ensure Tesseract can resolve its own DLLs when launched from a one-file bundle.
    os.environ['PATH'] = str(tess_root) + os.pathsep + os.environ.get('PATH', '')
    os.environ['TESSDATA_PREFIX'] = str(tessdata)
    pytesseract.pytesseract.tesseract_cmd = str(tess)
    # Validate language loading immediately, before opening the UI.
    try:
        import subprocess
        check = subprocess.run(
            [str(tess), '--list-langs', '--tessdata-dir', str(tessdata)],
            cwd=str(tess_root), env=os.environ.copy(),
            capture_output=True, text=True, timeout=20
        )
        output = (check.stdout or '') + '\n' + (check.stderr or '')
        if check.returncode != 0 or not re.search(r'^eng\s*$', output, re.M):
            raise RuntimeError(output.strip() or f'Tesseract exit code: {check.returncode}')
    except Exception as e:
        raise RuntimeError(
            'Gomulu Tesseract eng dilini yukleyemedi.\n'
            f'Tesseract: {tess}\nDil klasoru: {tessdata}\nAyrinti: {e}'
        ) from e


def norm(s):
    s = s.casefold().replace('ı', 'i')
    return re.sub(r'[^a-z0-9]+', '', s)


def find_tracked_item(line, items):
    """Match active item names anywhere in a newly displayed chat line."""
    cleaned = norm(line)
    # Prefer a specific variant (e.g. Raptor +1) over its shorter base name.
    matches = [item for item in items if norm(item) and norm(item) in cleaned]
    return max(matches, key=lambda item: len(norm(item)), default=None)


class Store:
    def __init__(self):
        BASE.mkdir(parents=True, exist_ok=True); SHOT_DIR.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL, player TEXT, item TEXT, amount INTEGER DEFAULT 0, screenshot TEXT, raw TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        ''')
        for item in DEFAULT_ITEMS:
            self.db.execute('INSERT OR IGNORE INTO items(name,enabled) VALUES(?,1)', (item,))
        self.db.commit()

    def items(self):
        return self.db.execute('SELECT name,enabled FROM items ORDER BY name COLLATE NOCASE').fetchall()
    def add_item(self, name):
        self.db.execute('INSERT OR IGNORE INTO items(name,enabled) VALUES(?,1)', (name.strip(),)); self.db.commit()
    def toggle_item(self, name, enabled):
        self.db.execute('UPDATE items SET enabled=? WHERE name=?', (int(enabled), name)); self.db.commit()
    def delete_item(self, name):
        self.db.execute('DELETE FROM items WHERE name=?', (name,)); self.db.commit()
    def active_items(self):
        return [r[0] for r in self.db.execute('SELECT name FROM items WHERE enabled=1')]
    def event(self, kind, player=None, item=None, amount=0, screenshot=None, raw=None):
        self.db.execute('INSERT INTO events(ts,kind,player,item,amount,screenshot,raw) VALUES(?,?,?,?,?,?,?)',
                        (datetime.now().isoformat(timespec='seconds'), kind, player, item, amount, screenshot, raw))
        self.db.commit()
    def stats(self):
        coin = self.db.execute("SELECT COALESCE(SUM(amount),0) FROM events WHERE kind='coin'").fetchone()[0]
        drops = self.db.execute("SELECT COUNT(*) FROM events WHERE kind='drop'").fetchone()[0]
        return coin, drops
    def item_stats(self):
        return self.db.execute("SELECT item,COUNT(*) FROM events WHERE kind='drop' GROUP BY item ORDER BY COUNT(*) DESC").fetchall()
    def player_stats(self):
        return self.db.execute("SELECT COALESCE(player,'Bilinmiyor'),item,COUNT(*) FROM events WHERE kind='drop' GROUP BY player,item ORDER BY player,item").fetchall()
    def recent(self, limit=100):
        return self.db.execute('SELECT ts,kind,player,item,amount,screenshot,raw FROM events ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    def all_events(self):
        return self.db.execute('SELECT ts,kind,player,item,amount,screenshot,raw FROM events ORDER BY id DESC').fetchall()
    def reset_session(self):
        self.db.execute('DELETE FROM events'); self.db.commit()
    def close(self): self.db.close()


class App:
    BG='#101116'; PANEL='#1b1e27'; CARD='#242834'; TEXT='#f4f5f8'; MUTED='#a4a9b8'; ACCENT='#8da7ff'; GREEN='#71d6a1'; RED='#ff8585'
    def __init__(self, root):
        self.root=root; self.root.title(APP_NAME); self.root.geometry('1120x740'); self.root.minsize(900,620); self.root.configure(bg=self.BG)
        self.store=Store(); self.region=None; self.running=False; self.worker=None; self.q=queue.Queue(); self.previous_rows=None; self.scan_interval=0.25
        self.page='Dashboard'; self._style(); self._layout(); self.refresh_all(); self.root.after(150,self.process_queue); self.root.protocol('WM_DELETE_WINDOW',self.close)

    def _style(self):
        st=ttk.Style(); st.theme_use('clam')
        st.configure('Treeview',background=self.CARD,foreground=self.TEXT,fieldbackground=self.CARD,rowheight=30,borderwidth=0)
        st.configure('Treeview.Heading',background=self.PANEL,foreground=self.MUTED,font=('Segoe UI',9,'bold'),relief='flat')
        st.map('Treeview',background=[('selected','#39435e')],foreground=[('selected',self.TEXT)])

    def _layout(self):
        self.sidebar=tk.Frame(self.root,bg='#151821',width=215); self.sidebar.pack(side='left',fill='y'); self.sidebar.pack_propagate(False)
        tk.Label(self.sidebar,text='◉  LOOT TRACKER',bg='#151821',fg=self.TEXT,font=('Segoe UI',16,'bold')).pack(anchor='w',padx=18,pady=(24,3))
        tk.Label(self.sidebar,text='KNIGHT ONLINE  ·  FARM ASSISTANT',bg='#151821',fg=self.MUTED,font=('Segoe UI',8)).pack(anchor='w',padx=19,pady=(0,28))
        self.nav={}
        for name in ['Dashboard','Loot Kayıtları','Item Yönetimi','Oyuncu İstatistikleri','Ekran Görüntüleri','Ayarlar']:
            b=tk.Button(self.sidebar,text='   '+name,anchor='w',command=lambda n=name:self.show_page(n),bg='#151821',fg=self.TEXT,activebackground='#2b3040',activeforeground='white',relief='flat',bd=0,font=('Segoe UI',10),padx=12,pady=12)
            b.pack(fill='x',padx=10,pady=2); self.nav[name]=b
        tk.Label(self.sidebar,text='V1  •  TEK OYUN PENCERESİ',bg='#151821',fg='#737b8d',font=('Segoe UI',8)).pack(side='bottom',anchor='w',padx=18,pady=18)
        self.main=tk.Frame(self.root,bg=self.BG); self.main.pack(side='left',fill='both',expand=True,padx=25,pady=22)
        top=tk.Frame(self.main,bg=self.BG); top.pack(fill='x')
        self.heading=tk.Label(top,text='Dashboard',bg=self.BG,fg=self.TEXT,font=('Segoe UI',23,'bold')); self.heading.pack(side='left')
        self.status=tk.Label(top,text='● DURDURULDU',bg=self.BG,fg=self.MUTED,font=('Segoe UI',9,'bold')); self.status.pack(side='right',pady=10)
        self.content=tk.Frame(self.main,bg=self.BG); self.content.pack(fill='both',expand=True,pady=(20,0))
        self.show_page('Dashboard')

    def clear_content(self):
        for w in self.content.winfo_children(): w.destroy()
    def card(self,parent,title,value,sub):
        f=tk.Frame(parent,bg=self.CARD,padx=18,pady=15); tk.Label(f,text=title,bg=self.CARD,fg=self.MUTED,font=('Segoe UI',10)).pack(anchor='w'); tk.Label(f,text=value,bg=self.CARD,fg=self.TEXT,font=('Segoe UI',24,'bold')).pack(anchor='w',pady=5); tk.Label(f,text=sub,bg=self.CARD,fg=self.MUTED,font=('Segoe UI',8)).pack(anchor='w'); return f
    def button(self,parent,text,cmd,primary=False):
        return tk.Button(parent,text=text,command=cmd,bg=('#5069b5' if primary else '#303646'),fg='white',activebackground='#647dc9',activeforeground='white',relief='flat',bd=0,font=('Segoe UI',9,'bold'),padx=14,pady=9,cursor='hand2')

    def show_page(self,name):
        self.page=name; self.heading.config(text=name); self.clear_content()
        for n,b in self.nav.items(): b.configure(bg=('#293149' if n==name else '#151821'))
        if name=='Dashboard': self.page_dashboard()
        elif name=='Item Yönetimi': self.page_items()
        elif name=='Loot Kayıtları': self.page_events()
        elif name=='Oyuncu İstatistikleri': self.page_players()
        elif name=='Ekran Görüntüleri': self.page_shots()
        else: self.page_settings()

    def page_dashboard(self):
        coin,drops=self.store.stats(); row=tk.Frame(self.content,bg=self.BG); row.pack(fill='x')
        self.card(row,'TOPLANAN COIN',f'{coin:,}'.replace(',','.'),'Picked up ... Coins mesajlarından').pack(side='left',fill='x',expand=True,padx=(0,8))
        self.card(row,'DEĞERLİ DROP',str(drops),'Takip listendeki eşyalardan').pack(side='left',fill='x',expand=True,padx=8)
        self.card(row,'TAKİP LİSTESİ',str(len(self.store.active_items())),'Aktif item sayısı').pack(side='left',fill='x',expand=True,padx=(8,0))
        ctl=tk.Frame(self.content,bg=self.PANEL,padx=18,pady=16); ctl.pack(fill='x',pady=18)
        tk.Label(ctl,text='EKRAN TAKİBİ',bg=self.PANEL,fg=self.TEXT,font=('Segoe UI',12,'bold')).pack(anchor='w')
        tk.Label(ctl,text='Knight Online tam ekranında sohbet / sistem mesajlarının olduğu alanı seç.',bg=self.PANEL,fg=self.MUTED,font=('Segoe UI',9)).pack(anchor='w',pady=5)
        bar=tk.Frame(ctl,bg=self.PANEL); bar.pack(fill='x',pady=(8,0))
        self.button(bar,'Mesaj Alanını Seç',self.select_region).pack(side='left')
        self.button(bar,'OCR Testi',self.ocr_test).pack(side='left',padx=8)
        self.button(bar,'Takibi Başlat',self.start,True).pack(side='left')
        self.button(bar,'Durdur',self.stop).pack(side='left',padx=8)
        self.region_label=tk.Label(ctl,text=self.region_text(),bg=self.PANEL,fg=self.ACCENT,font=('Segoe UI',9)); self.region_label.pack(anchor='w',pady=(10,0))
        lower=tk.Frame(self.content,bg=self.BG); lower.pack(fill='both',expand=True)
        a=tk.Frame(lower,bg=self.CARD,padx=15,pady=13); a.pack(side='left',fill='both',expand=True,padx=(0,8))
        tk.Label(a,text='SON DROP KAYITLARI',bg=self.CARD,fg=self.TEXT,font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(0,8))
        recent_wrap=tk.Frame(a,bg=self.CARD); recent_wrap.pack(fill='both',expand=True)
        self.recentbox=tk.Listbox(recent_wrap,bg=self.CARD,fg=self.TEXT,bd=0,highlightthickness=0,font=('Segoe UI',9)); recent_scroll=tk.Scrollbar(recent_wrap,orient='vertical',command=self.recentbox.yview); self.recentbox.configure(yscrollcommand=recent_scroll.set); self.recentbox.pack(side='left',fill='both',expand=True); recent_scroll.pack(side='right',fill='y')
        b=tk.Frame(lower,bg=self.CARD,padx=15,pady=13); b.pack(side='left',fill='both',expand=True,padx=(8,0))
        tk.Label(b,text='ITEM ÖZETİ',bg=self.CARD,fg=self.TEXT,font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(0,8))
        item_wrap=tk.Frame(b,bg=self.CARD); item_wrap.pack(fill='both',expand=True)
        self.itembox=tk.Listbox(item_wrap,bg=self.CARD,fg=self.TEXT,bd=0,highlightthickness=0,font=('Segoe UI',9)); item_scroll=tk.Scrollbar(item_wrap,orient='vertical',command=self.itembox.yview); self.itembox.configure(yscrollcommand=item_scroll.set); self.itembox.pack(side='left',fill='both',expand=True); item_scroll.pack(side='right',fill='y')
        self.refresh_dashboard()

    def refresh_dashboard(self):
        if self.page!='Dashboard': return
        if hasattr(self,'recentbox'):
            self.recentbox.delete(0,'end')
            shown=0
            for r in self.store.recent(100):
                if r[1]=='drop':
                    self.recentbox.insert('end',f'{r[0][11:]}  {r[2] or "?"}  →  {r[3]}'); shown+=1
                    if shown>=30: break
            self.itembox.delete(0,'end')
            for name,n in self.store.item_stats(): self.itembox.insert('end',f'{name}   × {n}')

    def page_items(self):
        box=tk.Frame(self.content,bg=self.PANEL,padx=18,pady=16); box.pack(fill='both',expand=True)
        tk.Label(box,text='Takip edilecek değerli itemler',bg=self.PANEL,fg=self.TEXT,font=('Segoe UI',13,'bold')).pack(anchor='w')
        tk.Label(box,text='Yalnızca etkin listedeki itemler kaydedilir. Diğer drop mesajları yok sayılır.',bg=self.PANEL,fg=self.MUTED,font=('Segoe UI',9)).pack(anchor='w',pady=5)
        row=tk.Frame(box,bg=self.PANEL); row.pack(fill='x',pady=8); ent=tk.Entry(row,bg=self.CARD,fg=self.TEXT,insertbackground='white',relief='flat',font=('Segoe UI',10)); ent.pack(side='left',fill='x',expand=True,ipady=9)
        def add():
            s=ent.get().strip()
            if s: self.store.add_item(s); ent.delete(0,'end'); self.refresh_items(tree)
        self.button(row,'Item Ekle',add,True).pack(side='left',padx=8)
        tree=ttk.Treeview(box,columns=('enabled',),show='tree headings',height=15); tree.heading('#0',text='Item adı'); tree.heading('enabled',text='Takip'); tree.column('#0',width=560); tree.column('enabled',width=100,anchor='center'); tree.pack(fill='both',expand=True,pady=8)
        self.refresh_items(tree)
        actions=tk.Frame(box,bg=self.PANEL); actions.pack(fill='x')
        def toggle():
            sel=tree.selection()
            if sel:
                name=tree.item(sel[0],'text'); current=tree.set(sel[0],'enabled')=='Açık'; self.store.toggle_item(name,not current); self.refresh_items(tree)
        def delete():
            sel=tree.selection()
            if sel:
                name=tree.item(sel[0],'text')
                if messagebox.askyesno('Item sil',f'{name} takip listesinden silinsin mi?'): self.store.delete_item(name); self.refresh_items(tree)
        self.button(actions,'Aç / Kapat',toggle).pack(side='left'); self.button(actions,'Seçileni Sil',delete).pack(side='left',padx=8)
        tk.Label(actions,text='Silmek için listeden bir item seç.',bg=self.PANEL,fg=self.MUTED,font=('Segoe UI',8)).pack(side='left',padx=10)
    def refresh_items(self,tree):
        tree.delete(*tree.get_children())
        for name,en in self.store.items(): tree.insert('','end',text=name,values=('Açık' if en else 'Kapalı',))

    def page_events(self):
        box=tk.Frame(self.content,bg=self.PANEL,padx=12,pady=12); box.pack(fill='both',expand=True)
        tree=ttk.Treeview(box,columns=('time','player','item','kind'),show='headings');
        for c,t,w in [('time','Tarih / Saat',150),('player','Oyuncu',180),('item','Item / Coin',300),('kind','Tür',100)]: tree.heading(c,text=t); tree.column(c,width=w)
        tree_scroll=ttk.Scrollbar(box,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=tree_scroll.set); tree.pack(side='left',fill='both',expand=True); tree_scroll.pack(side='right',fill='y')
        for r in self.store.all_events(): tree.insert('','end',values=(r[0],r[2] or '-',r[3] or (f'{r[4]:,} coin' if r[1]=='coin' else '-'),'Drop' if r[1]=='drop' else 'Coin'))
    def page_players(self):
        box=tk.Frame(self.content,bg=self.PANEL,padx=12,pady=12); box.pack(fill='both',expand=True)
        tree=ttk.Treeview(box,columns=('player','item','count'),show='headings');
        for c,t,w in [('player','Oyuncu',220),('item','Kazandığı item',400),('count','Adet',100)]: tree.heading(c,text=t); tree.column(c,width=w)
        player_scroll=ttk.Scrollbar(box,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=player_scroll.set); tree.pack(side='left',fill='both',expand=True); player_scroll.pack(side='right',fill='y')
        for r in self.store.player_stats(): tree.insert('','end',values=r)
    def page_shots(self):
        box=tk.Frame(self.content,bg=self.PANEL,padx=18,pady=16); box.pack(fill='both',expand=True)
        tk.Label(box,text='Drop ekran görüntüsü arşivi',bg=self.PANEL,fg=self.TEXT,font=('Segoe UI',13,'bold')).pack(anchor='w')
        tk.Label(box,text=str(SHOT_DIR),bg=self.PANEL,fg=self.MUTED,font=('Segoe UI',9)).pack(anchor='w',pady=8)
        shot_wrap=tk.Frame(box,bg=self.PANEL); shot_wrap.pack(fill='both',expand=True,pady=8)
        lb=tk.Listbox(shot_wrap,bg=self.CARD,fg=self.TEXT,bd=0,highlightthickness=0,font=('Segoe UI',9)); shot_scroll=ttk.Scrollbar(shot_wrap,orient='vertical',command=lb.yview); lb.configure(yscrollcommand=shot_scroll.set); lb.pack(side='left',fill='both',expand=True); shot_scroll.pack(side='right',fill='y')
        files=sorted(SHOT_DIR.glob('*.png'),reverse=True)
        for p in files: lb.insert('end',p.name)
        def open_file():
            if lb.curselection():
                p=SHOT_DIR/lb.get(lb.curselection()[0]); os.startfile(p) if os.name=='nt' else None
        self.button(box,'Seçili Görüntüyü Aç',open_file).pack(anchor='w')
    def page_settings(self):
        box=tk.Frame(self.content,bg=self.PANEL,padx=18,pady=16); box.pack(fill='both',expand=True)
        tk.Label(box,text='Veri ve sıfırlama',bg=self.PANEL,fg=self.TEXT,font=('Segoe UI',13,'bold')).pack(anchor='w')
        tk.Label(box,text='Kayıtlar bilgisayarda kalıcı olarak saklanır. Program yeniden açıldığında istatistikler devam eder.',bg=self.PANEL,fg=self.MUTED,font=('Segoe UI',9),wraplength=700,justify='left').pack(anchor='w',pady=10)
        self.button(box,'Mevcut farmı sıfırla (ekran görüntüleri kalır)',self.reset_farm).pack(anchor='w',pady=5)
        self.button(box,'Tüm geçmişi ve görüntüleri sil',self.delete_all).pack(anchor='w',pady=5)
        tk.Label(box,text='Veritabanı: '+str(DB_PATH),bg=self.PANEL,fg=self.MUTED,font=('Segoe UI',8)).pack(anchor='w',pady=15)
    def reset_farm(self):
        if messagebox.askyesno('Farmı sıfırla','Drop ve coin istatistikleri sıfırlansın mı? Ekran görüntüleri saklanır.'):
            self.store.reset_session(); self.refresh_all()
    def delete_all(self):
        if messagebox.askyesno('Tüm geçmişi sil','Bütün drop/coin kayıtları ve ekran görüntüleri kalıcı olarak silinecek. Emin misin?'):
            self.store.reset_session()
            for p in SHOT_DIR.glob('*.png'):
                try:p.unlink()
                except OSError:pass
            self.refresh_all()
    def refresh_all(self):
        if self.page=='Dashboard': self.show_page('Dashboard')

    def region_text(self): return f'Takip alanı: {self.region}' if self.region else 'Takip alanı henüz seçilmedi.'
    def select_region(self):
        self.root.withdraw(); self.root.after(250,self._overlay)
    def _overlay(self):
        w=tk.Toplevel(self.root); w.attributes('-fullscreen',True); w.attributes('-topmost',True); w.attributes('-alpha',0.28); w.configure(bg='black')
        c=tk.Canvas(w,bg='black',highlightthickness=0,cursor='cross'); c.pack(fill='both',expand=True); c.create_text(25,25,anchor='nw',fill='white',font=('Segoe UI',16,'bold'),text='Sohbet / sistem mesajlarının alanını seçin  •  ESC: iptal')
        state={}; rect=[None]
        def down(e): state.update(x=e.x_root,y=e.y_root,cx=e.x,cy=e.y); rect[0]=c.create_rectangle(e.x,e.y,e.x,e.y,outline='#8da7ff',width=3)
        def move(e):
            if rect[0]: c.coords(rect[0],state['cx'],state['cy'],e.x,e.y)
        def up(e):
            x1,y1=state['x'],state['y']; x2,y2=e.x_root,e.y_root
            if abs(x2-x1)>20 and abs(y2-y1)>10: self.region=(min(x1,x2),min(y1,y2),abs(x2-x1),abs(y2-y1))
            w.destroy(); self.root.deiconify(); self.root.lift(); self.show_page('Dashboard')
        def cancel(e=None): w.destroy(); self.root.deiconify(); self.root.lift()
        c.bind('<ButtonPress-1>',down); c.bind('<B1-Motion>',move); c.bind('<ButtonRelease-1>',up); w.bind('<Escape>',cancel); w.focus_force()
    def grab_region(self):
        l,t,w,h=self.region
        with mss.mss() as sct:
            shot=sct.grab({'left':l,'top':t,'width':w,'height':h})
            return Image.frombytes('RGB',shot.size,shot.rgb)
    def ocr_test(self):
        if not self.region: messagebox.showwarning('Alan gerekli','Önce mesaj alanını seç.'); return
        try:
            im=self.grab_region(); text=pytesseract.image_to_string(im,lang='eng',config=OCR_CONFIG)
            messagebox.showinfo('OCR test',text.strip() or 'Metin okunamadı. Alanı daha dar ve yazıların tamamını içerecek şekilde seç.')
        except Exception as e: messagebox.showerror('OCR hatası',str(e))
    def start(self):
        if not self.region: messagebox.showwarning('Alan gerekli','Önce mesaj alanını seç.'); return
        if not self.store.active_items(): messagebox.showwarning('Item gerekli','Item Yönetimi bölümünde en az bir itemi etkinleştir.'); return
        if self.running:return
        self.previous_rows=None; self.running=True; self.status.config(text='● TAKİP AKTİF',fg=self.GREEN); self.worker=threading.Thread(target=self.scan_loop,daemon=True); self.worker.start()
    def stop(self): self.running=False; self.status.config(text='● DURDURULDU',fg=self.MUTED)
    def scan_loop(self):
        # İlk kare yalnızca referans alınır; ekranda zaten duran eski satırlar sayılmaz.
        self.previous_rows=None
        while self.running:
            try:
                im=self.grab_region(); data=pytesseract.image_to_data(im,lang='eng',config=OCR_CONFIG,output_type=Output.DICT)
                grouped={}
                for i,txt in enumerate(data['text']):
                    txt=txt.strip()
                    try: conf=float(data['conf'][i])
                    except (ValueError,TypeError): conf=-1
                    # A low-confidence word may still contain the tracked name;
                    # OCR Testi uses the same unfiltered Tesseract output.
                    if not txt or conf<0: continue
                    key=(data['block_num'][i],data['par_num'][i],data['line_num'][i])
                    grouped.setdefault(key,[]).append((txt,int(data['left'][i]),int(data['top'][i]),int(data['width'][i]),int(data['height'][i])))
                rows=[]
                for words in grouped.values():
                    words.sort(key=lambda x:x[1]); line=' '.join(x[0] for x in words).strip()
                    if not line: continue
                    y=min(x[2] for x in words); x=min(x[1] for x in words); right=max(x[1]+x[3] for x in words); bottom=max(x[2]+x[4] for x in words)
                    rows.append({'sig':norm(line),'line':line,'box':(x,y,right,bottom)})
                rows.sort(key=lambda r:r['box'][1])
                current=[r['sig'] for r in rows]
                if self.previous_rows is not None:
                    # Sequence alignment recognizes rows that remain while the chat scrolls.
                    # Newly inserted rows are processed once, including identical consecutive drops.
                    matcher=difflib.SequenceMatcher(a=self.previous_rows,b=current,autojunk=False)
                    new_indexes=[]
                    for tag,i1,i2,j1,j2 in matcher.get_opcodes():
                        if tag in ('insert','replace'):
                            new_indexes.extend(range(j1,j2))
                    for idx in new_indexes:
                        row=rows[idx]
                        self.handle_line(im,row['line'],row['box'])
                self.previous_rows=current
            except Exception as e:
                self.q.put(('error',str(e))); self.running=False; break
            time.sleep(self.scan_interval)
    def handle_line(self,im,line,box):
        cm=re.search(r'\bpicked\s+up\s+([\d,\.]+)\s+coins?\b',line,re.I)
        if cm:
            amount=int(re.sub(r'[^0-9]','',cm.group(1)) or 0)
            if amount>0: self.q.put(('coin',amount,line))
            return
        match=find_tracked_item(line,self.store.active_items())
        if not match:return
        gm=re.match(r'^\s*(.+?)\s+got\s+(.+?)\s*$',line,re.I)
        player=gm.group(1).strip() if gm else None
        # Save full line plus vertical padding to avoid clipping glyphs/shadows.
        pad=16; crop=im.crop((max(0,box[0]-8),max(0,box[1]-pad),min(im.width,box[2]+8),min(im.height,box[3]+pad)))
        stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f'); path=SHOT_DIR/f'{stamp}_{re.sub("[^A-Za-z0-9_-]","_",match)[:30]}.png'; crop.save(path)
        self.q.put(('drop',player,match,str(path),line))
    def process_queue(self):
        try:
            while True:
                msg=self.q.get_nowait()
                if msg[0]=='coin': self.store.event('coin',amount=msg[1],raw=msg[2])
                elif msg[0]=='drop': self.store.event('drop',player=msg[1],item=msg[2],screenshot=msg[3],raw=msg[4]); self.beep()
                elif msg[0]=='error': self.status.config(text='● OCR HATASI',fg=self.RED); messagebox.showerror('OCR hatası',msg[1])
                if msg[0] in ('coin','drop'): self.refresh_dashboard()
        except queue.Empty: pass
        self.root.after(150,self.process_queue)
    def beep(self):
        try:
            import winsound; winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception: self.root.bell()
    def close(self):
        self.running=False
        try:self.store.close()
        except Exception:pass
        self.root.destroy()

if __name__=='__main__':
    root=tk.Tk(); App(root); root.mainloop()
