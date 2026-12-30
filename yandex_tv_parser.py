import requests
from bs4 import BeautifulSoup
from datetime import datetime
import json
import time
import os
import re
from typing import List, Dict, Optional


class YandexTVParser:
    """
    Парсер телепрограммы Яндекс.ТВ.
    Совместим с Python 3.9.x.
    """

    BASE_URL = "https://tv.yandex.ru/225/channel/{channel_id}"
    CATALOG_URL = "https://tv.yandex.ru/225/channels"
    IDS_CACHE_FILE = "channel_ids.json"

    # Желаемые каналы: ключ -> человекочитаемое имя для поиска в каталоге
    CHANNELS = {
        'ntv': 'НТВ',
        'russia1': 'Россия 1',
        'sts': 'СТС',
        'tnt': 'ТНТ',
        'channel5': '5 канал',
        'domashniy': 'Домашний',
    }

    CHANNEL_NAMES = dict(CHANNELS)

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            ),
            'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        })
        # Кэш соответствия ключ -> id канала
        self._ids = self._load_ids_cache()

    # ---------- кэш id каналов ----------

    def _load_ids_cache(self) -> Dict[str, str]:
        if os.path.exists(self.IDS_CACHE_FILE):
            try:
                with open(self.IDS_CACHE_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return {}

    def _save_ids_cache(self, ids: Dict[str, str]) -> None:
        try:
            with open(self.IDS_CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump(ids, f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    # ---------- автопоиск id ----------

    def resolve_channel_ids(self, force: bool = False) -> Dict[str, str]:
        """
        Находит актуальные id каналов на странице каталога Яндекса.
        Сохраняет в кэш. Если кэш есть и force=False — использует его.
        """
        if self._ids and not force:
            return self._ids

        print("🔎 Ищу id каналов в каталоге Яндекса...")
        try:
            resp = self.session.get(self.CATALOG_URL, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"❌ Не удалось загрузить каталог: {e}")
            return self._ids

        soup = BeautifulSoup(resp.text, 'lxml')
        found: Dict[str, str] = {}

        # Собираем все ссылки вида /channel/<id> и их текст
        for a in soup.find_all('a', href=True):
            href = a['href']
            m = re.search(r'/channel/([a-z0-9\-]+)', href)
            if not m:
                continue
            cid = m.group(1)
            label = a.get_text(strip=True)
            if not label:
                continue
            # Сопоставляем с нужными каналами по названию
            for key, ru_name in self.CHANNELS.items():
                if key in found:
                    continue
                # нормализуем для сравнения
                if self._names_match(ru_name, label):
                    found[key] = cid

        # Что не нашли в каталоге — ставим разумные дефолты
        defaults = {
            'ntv': 'ntv-11', 'russia1': 'rtr', 'sts': 'sts',
            'tnt': 'tnt', 'channel5': '5tv', 'domashniy': 'domashniy',
        }
        for key, cid in defaults.items():
            found.setdefault(key, cid)

        self._ids = found
        self._save_ids_cache(found)
        print(f"✅ Найдено id: {found}")
        return found

    @staticmethod
    def _names_match(target: str, label: str) -> bool:
        t = target.lower().replace(' ', '').replace('-', '')
        l = label.lower().replace(' ', '').replace('-', '')
        if not t or not l:
            return False
        return t in l or l in t or t.rstrip('0123456789') == l.rstrip('0123456789')

    # ---------- парсинг расписания ----------

    def get_channel_url(self, channel_key: str, date: Optional[str] = None) -> str:
        cid = self._ids.get(channel_key)
        if not cid:
            self.resolve_channel_ids()
            cid = self._ids.get(channel_key, channel_key)
        url = self.BASE_URL.format(channel_id=cid)
        if date:
            url += f"?date={date}"
        return url

    def parse_channel(self, channel_key: str, date: Optional[str] = None) -> List[Dict]:
        url = self.get_channel_url(channel_key, date)
        name = self.CHANNEL_NAMES.get(channel_key, channel_key)
        print(f"📡 Парсим {name} ({url})...")

        try:
            resp = self.session.get(url, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"❌ Ошибка загрузки {channel_key}: {e}")
            return []

        soup = BeautifulSoup(resp.text, 'lxml')
        programs = self._parse_html_items(soup)
        if not programs:
            programs = self._parse_from_json_state(resp.text)

        print(f"🔍 {name}: найдено {len(programs)} передач")
        return programs

    def parse_all_channels(self, date: Optional[str] = None) -> Dict[str, List[Dict]]:
        self.resolve_channel_ids()
        result: Dict[str, List[Dict]] = {}
        for key in self.CHANNELS:
            result[key] = self.parse_channel(key, date)
            time.sleep(1.5)  # пауза, чтобы не словить rate-limit
        return result

    # ---------- селекторы ----------

    def _parse_html_items(self, soup) -> List[Dict]:
        programs: List[Dict] = []
        # Вариант 1: data-test-id (стабильнее классов)
        items = soup.find_all(attrs={'data-test-id': 'schedule-item'})
        if not items:
            # Вариант 2: классы
            items = soup.find_all('div', class_='schedule__item')
        if not items:
            # Вариант 3: li
            items = soup.find_all('li', class_='schedule__item')
        for it in items:
            p = self._extract_program(it)
            if p:
                programs.append(p)
        return programs

    def _extract_program(self, item) -> Optional[Dict]:
        try:
            time_str = self._find_text(item, 'schedule-item-time', 'schedule__item-time')
            title = self._find_text(item, 'schedule-item-title', 'schedule__item-title')
            if not title:
                return None
            desc = self._find_text(item, 'schedule-item-description', 'schedule__item-description')
            genre = self._find_text(item, 'schedule-item-genre', 'schedule__item-genre')

            is_premiere = bool(item.find(attrs={'data-test-id': 'schedule-item-premiere'})) \
                or bool(item.find(class_='schedule__item-premiere')) \
                or 'Премьера' in title

            return {
                'time': time_str or '—',
                'title': title,
                'description': desc or '',
                'genre': genre or '',
                'is_premiere': is_premiere,
                'content_type': self._detect_content_type(title, desc or '', genre or ''),
                'parsed_at': datetime.now().isoformat(),
            }
        except Exception as e:
            print(f"⚠️ Ошибка элемента: {e}")
            return None

    def _find_text(self, root, test_id: str, class_name: str) -> str:
        el = root.find(attrs={'data-test-id': test_id})
        if not el:
            el = root.find(class_=class_name)
        return el.get_text(strip=True) if el else ''

    def _parse_from_json_state(self, html: str) -> List[Dict]:
        """
        Фallback: Яндекс рендерит часть данных в JSON (state/props).
        Ищем строки с расписанием в <script>.
        """
        programs: List[Dict] = []
        # ищем блоки с названием и временем в любом JSON-скрипте
        for m in re.finditer(r'"time"\s*:\s*"(\d{2}:\d{2})"[^}]*?"(?:title|name)"\s*:\s*"([^"]+)"', html):
            t, title = m.group(1), m.group(2)
            if not title:
                continue
            programs.append({
                'time': t,
                'title': title,
                'description': '',
                'genre': '',
                'is_premiere': 'Премьера' in title,
                'content_type': self._detect_content_type(title, '', ''),
                'parsed_at': datetime.now().isoformat(),
            })
        return programs

    # ---------- фильтры / утилиты ----------

    @staticmethod
    def _detect_content_type(title: str, description: str, genre: str) -> str:
        text = f"{title} {description} {genre}".lower()
        if any(w in text for w in ['сериал', 'серия', 'серии']):
            return 'series'
        if any(w in text for w in ['мульт', 'анимаци']):
            return 'cartoon'
        if any(w in text for w in ['фильм', 'кино', 'мелодрам', 'комеди', 'триллер', 'детектив', 'фэнтези', 'драма']):
            return 'movie'
        if any(w in text for w in ['новост', 'сегодня', 'чп', 'место встречи']):
            return 'news'
        if any(w in text for w in ['шоу', 'концерт', 'преми', 'церемони', 'граммофон']):
            return 'show'
        return 'other'

    def filter_premieres(self, programs: List[Dict]) -> List[Dict]:
        return [p for p in programs if p.get('is_premiere')]

    def filter_by_type(self, programs: List[Dict], content_type: str) -> List[Dict]:
        return [p for p in programs if p.get('content_type') == content_type]

    def filter_evening(self, programs: List[Dict], start_hour: int = 18, end_hour: int = 24) -> List[Dict]:
        out = []
        for p in programs:
            try:
                h = int(p['time'].split(':')[0])
            except (ValueError, IndexError):
                continue
            if start_hour <= h < end_hour:
                out.append(p)
        return out

    def get_top_premieres(self, all_data: Dict[str, List[Dict]]) -> Dict[str, List[Dict]]:
        res = {}
        for key, progs in all_data.items():
            pr = self.filter_premieres(progs)
            if pr:
                res[self.CHANNEL_NAMES.get(key, key)] = pr
        return res

    def save_to_json(self, data, filename: str = 'tv_schedule.json') -> None:
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"💾 Сохранено в {filename}")

    def load_from_json(self, filename: str = 'tv_schedule.json') -> Dict:
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def format_for_telegram(self, channel_key: str, programs: List[Dict], max_items: int = 10) -> str:
        name = self.CHANNEL_NAMES.get(channel_key, channel_key)
        if not programs:
            return ''
        msg = f"📺 **{name}**\n"
        for p in programs[:max_items]:
            mark = "🔥 " if p.get('is_premiere') else ""
            msg += f"{mark}⏰ {p['time']} — {p['title']}\n"
            if p.get('description'):
                msg += f"   _{p['description'][:80]}_\n"
        return msg + "\n"


if __name__ == '__main__':
    parser = YandexTVParser()
    all_data = parser.parse_all_channels()
    parser.save_to_json(all_data)
    premieres = parser.get_top_premieres(all_data)
    print("\n🔥 Премьеры:", {k: len(v) for k, v in premieres.items()})
