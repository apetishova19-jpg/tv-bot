import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
import gzip
import json
import os
import re
import time
from typing import List, Dict, Optional
from pytrends.request import TrendReq


class TVAnalyticsParser:
    """
    Парсер телепрограммы с аналитикой потенциала тайтлов.
    Оценивает фильмы/сериалы по реальным данным: поисковый спрос, рейтинги, время показа.
    """

    EPG_URL = 'http://iptvx.one/EPG'
    
    # Каналы для мониторинга
    CHANNELS = {
        'ntv': 'НТВ',
        'russia1': 'Россия 1',
        'sts': 'СТС',
        'tnt': 'ТНТ',
        'channel5': 'Пятый канал',
        'domashniy': 'Домашний',
    }

    CHANNEL_NAMES = dict(CHANNELS)

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
        })
        # Кэш для рейтингов Кинопоиска (чтобы не парсить повторно)
        self.kinopoisk_cache = self._load_cache('kinopoisk_cache.json')
        # Кэш для поискового спроса
        self.search_demand_cache = self._load_cache('search_demand_cache.json')

    def _load_cache(self, filename: str) -> Dict:
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def _save_cache(self, data: Dict, filename: str) -> None:
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ---------- Парсинг телепрограммы ----------

    def parse_week_program(self) -> Dict[str, List[Dict]]:
        """Парсит программу на 7 дней и возвращает только фильмы/сериалы"""
        print("📡 Скачиваю XMLTV-фид...")
        content = self._download_epg()
        root = ET.fromstring(content)

        # Маппинг ID каналов
        id_to_key = self._map_channel_ids(root)
        
        result = {k: [] for k in self.CHANNELS}
        today = datetime.now().date()

        for prog in root.findall('programme'):
            ch_id = prog.get('channel', '')
            key = id_to_key.get(ch_id)
            if not key:
                continue

            start = self._parse_time(prog.get('start', ''))
            if start is None:
                continue
            
            # Только следующие 7 дней
            if start.date() < today or (start.date() - today).days >= 7:
                continue

            title = self._get_text(prog, 'title')
            description = self._get_text(prog, 'desc')
            category = self._get_text(prog, 'category')
            
            # Определяем тип контента
            content_type = self._detect_content_type(title, description, category)
            
            # Пропускаем не фильмы/сериалы
            if content_type not in ['movie', 'series']:
                continue

            is_premiere = self._is_premiere(prog, title, description)
            
            result[key].append({
                'time': start.strftime('%H:%M'),
                'date': start.strftime('%Y-%m-%d'),
                'datetime': start,
                'title': title,
                'description': description[:200] if description else '',
                'genre': category,
                'is_premiere': is_premiere,
                'content_type': content_type,
                'channel': key,
            })

        # Сортируем по дате и времени
        for key in result:
            result[key].sort(key=lambda p: (p['date'], p['time']))

        total = sum(len(v) for v in result.values())
        print(f"✅ Найдено {total} фильмов/сериалов на неделю")
        return result

    def _download_epg(self):
        resp = self.session.get(self.EPG_URL, timeout=30)
        resp.raise_for_status()
        content = resp.content
        try:
            content = gzip.decompress(content)
        except OSError:
            pass
        return content

    def _map_channel_ids(self, root) -> Dict[str, str]:
        id_to_key = {}
        for ch in root.findall('channel'):
            ch_id = ch.get('id', '')
            display = ch.find('display-name')
            name = display.text if display is not None else ''
            for key, ru_name in self.CHANNELS.items():
                if ru_name.lower() in name.lower() or key in ch_id.lower():
                    id_to_key[ch_id] = key
                    break
        return id_to_key

    @staticmethod
    def _parse_time(value):
        if not value:
            return None
        try:
            dt_part = value.split()[0]
            return datetime.strptime(dt_part[:12], '%Y%m%d%H%M')
        except (ValueError, IndexError):
            return None

    @staticmethod
    def _get_text(element, tag):
        el = element.find(tag)
        return el.text.strip() if el is not None and el.text else ''

    @staticmethod
    def _detect_content_type(title, description, genre):
        text = f"{title} {description} {genre}".lower()
        if any(w in text for w in ['сериал', 'серия', 'серии', 'сезон']):
            return 'series'
        if any(w in text for w in ['фильм', 'кино', 'мелодрам', 'комеди', 'триллер', 'детектив', 'фэнтези', 'драма']):
            return 'movie'
        return 'other'

    @staticmethod
    def _is_premiere(prog, title, description):
        premiere_el = prog.find('premiere')
        if premiere_el is not None:
            return True
        return 'Премьера' in title or 'Премьера' in description

    # ---------- Аналитика потенциала ----------

    def analyze_titles(self, programs: Dict[str, List[Dict]]) -> List[Dict]:
        """
        Анализирует потенциал каждого тайтла и возвращает отсортированный список.
        """
        all_titles = []
        for channel_key, progs in programs.items():
            for prog in progs:
                analysis = self._analyze_single_title(prog)
                all_titles.append(analysis)

        # Сортируем по потенциалу (от высокого к низкому)
        all_titles.sort(key=lambda x: x['potential_score'], reverse=True)
        
        return all_titles

    def _analyze_single_title(self, prog: Dict) -> Dict:
        """Анализирует один тайтл по 4 факторам"""
        title = prog['title']
        
        # 1. Поисковый спрос (40%)
        search_score = self._get_search_demand_score(title)
        
        # 2. Рейтинг Кинопоиска (25%)
        rating_score = self._get_kinopoisk_rating_score(title)
        
        # 3. Время показа (20%)
        time_score = self._calculate_time_score(prog['time'])
        
        # 4. Статус премьеры (15%)
        premiere_score = 100 if prog['is_premiere'] else 30

        # Итоговый score (0-100)
        potential_score = (
            search_score * 0.40 +
            rating_score * 0.25 +
            time_score * 0.20 +
            premiere_score * 0.15
        )

        return {
            **prog,
            'search_score': round(search_score, 1),
            'rating_score': round(rating_score, 1),
            'time_score': round(time_score, 1),
            'premiere_score': round(premiere_score, 1),
            'potential_score': round(potential_score, 1),
            'potential_level': self._get_potential_level(potential_score),
        }

    def _get_search_demand_score(self, title: str) -> float:
        """
        Оценивает поисковый спрос по названию.
        Использует Google Trends (бесплатно, без API ключа).
        """
        # Проверяем кэш
        cache_key = title.lower().strip()
        if cache_key in self.search_demand_cache:
            cached = self.search_demand_cache[cache_key]
            # Кэш действителен 7 дней
            if (datetime.now().timestamp() - cached.get('timestamp', 0)) < 7 * 86400:
                return cached['score']

        # Парсим Google Trends
        try:
            pytrends = TrendReq(hl='ru-RU', tz=180)
            pytrends.build_payload([title], timeframe='today 1-m', geo='RU')
            interest = pytrends.interest_over_time()
            
            if not interest.empty:
                avg_interest = interest[title].mean()
                score = min(100, avg_interest * 2)  # Нормализуем до 0-100
            else:
                score = 10  # Минимальный score если нет данных
        except Exception as e:
            print(f"⚠️ Ошибка Google Trends для '{title}': {e}")
            score = 10  # Дефолтное значение

        # Сохраняем в кэш
        self.search_demand_cache[cache_key] = {
            'score': score,
            'timestamp': datetime.now().timestamp()
        }
        self._save_cache(self.search_demand_cache, 'search_demand_cache.json')
        
        return score

    def _get_kinopoisk_rating_score(self, title: str) -> float:
        """
        Получает рейтинг с Кинопоиска и конвертирует в score.
        """
        cache_key = title.lower().strip()
        if cache_key in self.kinopoisk_cache:
            cached = self.kinopoisk_cache[cache_key]
            if (datetime.now().timestamp() - cached.get('timestamp', 0)) < 30 * 86400:
                return cached['score']

        # Парсим Кинопоиск (упрощенно - через поиск)
        try:
            rating = self._search_kinopoisk_rating(title)
            if rating:
                # Рейтинг 0-10 конвертируем в score 0-100
                score = rating * 10
            else:
                score = 50  # Средний score если не нашли
        except Exception as e:
            print(f"⚠️ Ошибка Кинопоиска для '{title}': {e}")
            score = 50

        self.kinopoisk_cache[cache_key] = {
            'score': score,
            'timestamp': datetime.now().timestamp()
        }
        self._save_cache(self.kinopoisk_cache, 'kinopoisk_cache.json')
        
        return score

    def _search_kinopoisk_rating(self, title: str) -> Optional[float]:
        """Ищет рейтинг фильма на Кинопоиске"""
        # Упрощенный парсинг (в реальности нужен API или более сложный парсер)
        try:
            search_url = f"https://www.kinopoisk.ru/suggest/index.php"
            params = {'query': title, 'limit': 1}
            resp = self.session.get(search_url, params=params, timeout=5)
            
            if resp.status_code == 200:
                data = resp.json()
                if data.get('items'):
                    item = data['items'][0]
                    rating = item.get('rating', 0)
                    return float(rating) if rating else None
        except Exception:
            pass
        return None

    @staticmethod
    def _calculate_time_score(time_str: str) -> float:
        """
        Оценивает время показа.
        Прайм-тайм (19:00-23:00) = максимум зрителей.
        """
        try:
            hour = int(time_str.split(':')[0])
            if 19 <= hour <= 23:
                return 100  # Прайм-тайм
            elif 17 <= hour <= 18 or 0 <= hour <= 1:
                return 70  # Околопрайм
            elif 12 <= hour <= 16:
                return 40  # Дневное время
            else:
                return 20  # Ночь/раннее утро
        except (ValueError, IndexError):
            return 50

    @staticmethod
    def _get_potential_level(score: float) -> str:
        if score >= 75:
            return '🔥🔥🔥 ВЫСОКИЙ'
        elif score >= 50:
            return '🔥🔥 СРЕДНИЙ'
        elif score >= 25:
            return '🔥 НИЗКИЙ'
        else:
            return '⚪ МИНИМАЛЬНЫЙ'

    # ---------- Форматирование отчета ----------

    def generate_report(self, analyzed_titles: List[Dict], top_n: int = 20) -> str:
        """Генерирует текстовый отчет по топ-N тайтлам"""
        report = "📊 **АНАЛИТИКА ТЕЛЕПРОГРАММЫ НА НЕДЕЛЮ**\n\n"
        report += f"🎯 Топ-{top_n} фильмов/сериалов по потенциалу:\n\n"

        for i, title in enumerate(analyzed_titles[:top_n], 1):
            channel_name = self.CHANNEL_NAMES.get(title['channel'], title['channel'])
            premiere_mark = "🆕 " if title['is_premiere'] else ""
            
            report += f"**{i}. {premiere_mark}{title['title']}**\n"
            report += f"   📺 {channel_name} | 📅 {title['date']} | ⏰ {title['time']}\n"
            report += f"   🎬 {title['content_type'].upper()} | {title['genre'] or 'жанр не указан'}\n"
            report += f"   📈 Потенциал: **{title['potential_score']}/100** ({title['potential_level']})\n"
            report += f"   🔍 Поисковый спрос: {title['search_score']}/100\n"
            report += f"   ⭐ Рейтинг Кинопоиска: {title['rating_score']}/100\n"
            report += f"   🕐 Время показа: {title['time_score']}/100\n"
            report += f"   🆕 Премьера: {'Да' if title['is_premiere'] else 'Нет'}\n\n"

        # Статистика по каналам
        report += "\n📊 **СТАТИСТИКА ПО КАНАЛАМ:**\n\n"
        channel_stats = {}
        for title in analyzed_titles:
            ch = title['channel']
            if ch not in channel_stats:
                channel_stats[ch] = {'count': 0, 'avg_score': 0, 'premieres': 0}
            channel_stats[ch]['count'] += 1
            channel_stats[ch]['avg_score'] += title['potential_score']
            if title['is_premiere']:
                channel_stats[ch]['premieres'] += 1

        for ch, stats in channel_stats.items():
            ch_name = self.CHANNEL_NAMES.get(ch, ch)
            avg = stats['avg_score'] / stats['count'] if stats['count'] > 0 else 0
            report += f"📺 **{ch_name}**: {stats['count']} тайтлов | Средний потенциал: {avg:.1f} | Премьер: {stats['premieres']}\n"

        return report

    def format_for_telegram(self, analyzed_titles: List[Dict], top_n: int = 10) -> str:
        """Форматирует топ-N для отправки в Telegram"""
        if not analyzed_titles:
            return "✨ На этой неделе интересных фильмов/сериалов не найдено"

        message = "🎬 **ТОП-10 ТАЙТЛОВ НЕДЕЛИ**\n\n"
        
        for i, title in enumerate(analyzed_titles[:top_n], 1):
            channel_name = self.CHANNEL_NAMES.get(title['channel'], title['channel'])
            premiere_mark = "🆕 " if title['is_premiere'] else ""
            level_emoji = "🔥" if title['potential_score'] >= 75 else "⚡"
            
            message += f"{level_emoji} **{i}. {premiere_mark}{title['title']}**\n"
            message += f"   {channel_name} | {title['date']} {title['time']} | Потенциал: {title['potential_score']}\n\n"

        return message

    def save_report(self, analyzed_titles: List[Dict], filename: str = 'tv_analytics_report.json') -> None:
        """Сохраняет полный отчет в JSON"""
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(analyzed_titles, f, ensure_ascii=False, indent=2)
        print(f"💾 Отчет сохранен в {filename}")


if __name__ == '__main__':
    parser = TVAnalyticsParser()
    
    print("=" * 60)
    print("🎯 АНАЛИТИКА ТЕЛЕПРОГРАММЫ НА НЕДЕЛЮ")
    print("=" * 60)
    
    # Парсим программу
    programs = parser.parse_week_program()
    
    # Анализируем потенциал
    print("\n📊 Анализирую потенциал тайтлов...")
    analyzed = parser.analyze_titles(programs)
    
    # Генерируем отчет
    report = parser.generate_report(analyzed, top_n=20)
    print("\n" + report)
    
    # Сохраняем
    parser.save_report(analyzed)
    
    # Telegram-версия
    tg_message = parser.format_for_telegram(analyzed, top_n=10)
    print("\n📨 TELEGRAM-ВЕРСИЯ:")
    print(tg_message)
