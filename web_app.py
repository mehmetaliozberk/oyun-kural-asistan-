from __future__ import annotations

import html
import json
import math
import re
import traceback
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
HOST = "127.0.0.1"
PORT = 5000


STOPWORDS = {
    "acaba",
    "ama",
    "bana",
    "ben",
    "bir",
    "bunu",
    "bu",
    "da",
    "de",
    "daha",
    "diğer",
    "diye",
    "edebilir",
    "edebilirim",
    "en",
    "evet",
    "gibi",
    "hangi",
    "ile",
    "için",
    "kaç",
    "kadar",
    "kendi",
    "mı",
    "mi",
    "mu",
    "mü",
    "nasıl",
    "ne",
    "nerede",
    "oyun",
    "oyunda",
    "oyuncu",
    "oyuncuyla",
    "sırasında",
    "var",
    "ve",
    "veya",
}


ENTITY_PATTERNS = {
    "GAME_PHASE": [
        "zar atma",
        "ticaret",
        "inşa",
        "üretim",
        "soyguncu",
        "senaryo",
        "tur",
        "açık artırma",
        "gelir",
        "ceza",
    ],
    "ITEM": [
        "kaynak",
        "kart",
        "ev",
        "şehir",
        "otel",
        "yol",
        "gelişim kartı",
        "eşya",
        "altın",
        "tapu",
        "kira",
    ],
    "ACTION": [
        "takas",
        "satın al",
        "kur",
        "çevir",
        "hareket",
        "saldır",
        "ödeme",
        "sat",
        "rehin",
    ],
}


@dataclass
class RuleChunk:
    id: str
    game: str
    source: str
    section: str
    text: str
    entities: dict[str, list[str]] = field(default_factory=dict)
    tokens: set[str] = field(default_factory=set)


def normalize(text: str) -> str:
    return text.casefold().replace("İ".casefold(), "i")


def tokenize(text: str) -> list[str]:
    return [
        token
        for token in re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9]+", normalize(text))
        if len(token) > 1 and token not in STOPWORDS
    ]


def detect_entities(text: str) -> dict[str, list[str]]:
    lowered = normalize(text)
    found: dict[str, list[str]] = {}
    for label, patterns in ENTITY_PATTERNS.items():
        matches = [pattern for pattern in patterns if pattern in lowered]
        if matches:
            found[label] = matches
    return found


def split_chunks(text: str, max_tokens: int = 200) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks: list[str] = []
    current: list[str] = []
    count = 0

    for sentence in sentences:
        words = tokenize(sentence)
        if current and count + len(words) > max_tokens:
            chunks.append(" ".join(current).strip())
            current = []
            count = 0
        current.append(sentence.strip())
        count += len(words)

    if current:
        chunks.append(" ".join(current).strip())
    return [chunk for chunk in chunks if chunk]


SEED_RULES = [
    {
        "game": "Catan",
        "source": "Catan resmi kural kitabı, temel oyun",
        "section": "Ticaret",
        "text": (
            "Ticaret aşamasında aktif oyuncu diğer oyunculara kaynak kartı takası teklif edebilir. "
            "Oyuncular yalnızca sırası gelen oyuncuyla ticaret yapabilir; iki pasif oyuncu kendi aralarında takas yapamaz. "
            "Liman ticaretinde oyuncu gerekli oranda aynı kaynakları bankaya vererek istediği bir kaynağı alır."
        ),
    },
    {
        "game": "Catan",
        "source": "Catan resmi kural kitabı, temel oyun",
        "section": "İnşa",
        "text": (
            "Bir yerleşim yeri inşa etmek için odun, tuğla, koyun ve buğday ödenir. "
            "Yeni yerleşim, mevcut herhangi bir yerleşim veya şehirden en az iki yol kesişimi uzakta olmalıdır. "
            "Bir şehir kurmak için oyuncu kendi yerleşimlerinden birini yükseltir ve iki buğday ile üç cevher öder."
        ),
    },
    {
        "game": "Catan",
        "source": "Catan resmi kural kitabı, temel oyun",
        "section": "Soyguncu",
        "text": (
            "Zar sonucu yedi olduğunda üretim yapılmaz. Elinde yediden fazla kaynak kartı olan her oyuncu kartlarının yarısını atar. "
            "Aktif oyuncu soyguncuyu farklı bir araziye taşır ve o araziye komşu olan bir oyuncudan rastgele bir kaynak kartı çeker."
        ),
    },
    {
        "game": "Monopoly",
        "source": "Monopoly resmi kural kitabı",
        "section": "Ev ve otel",
        "text": (
            "Bir renk grubundaki tüm arsaların sahibi olan oyuncu, arsalarına ev satın alabilir. "
            "Bir arsada dört ev olduğunda oyuncu bu dört evi bankaya iade ederek ve otel bedelini ödeyerek otel satın alabilir. "
            "Bir arsada otel varsa ayrıca ev bulunmaz."
        ),
    },
    {
        "game": "Monopoly",
        "source": "Monopoly resmi kural kitabı",
        "section": "Tapu ve kira",
        "text": (
            "Başka bir oyuncunun sahip olduğu arsaya gelen oyuncu, tapu kartında yazan kirayı öder. "
            "Arsa ipotekliyse kira alınmaz. Aynı renk grubunun tamamına sahip olmak, üzerine bina yapılmamış arsaların kirasını artırır."
        ),
    },
    {
        "game": "Monopoly",
        "source": "Monopoly resmi kural kitabı",
        "section": "Açık artırma",
        "text": (
            "Bir oyuncu satın alınmamış bir mülke geldiğinde mülkü belirtilen fiyattan alabilir. "
            "Satın almazsa banka mülkü açık artırmaya çıkarır ve tüm oyuncular teklif verebilir."
        ),
    },
    {
        "game": "Gloomhaven",
        "source": "Gloomhaven kural kitabı",
        "section": "Tur yapısı",
        "text": (
            "Her turda oyuncular iki kart seçer ve bu kartlardan birinin inisiyatif değerini kullanır. "
            "Sıra inisiyatif değerlerine göre belirlenir. Oyuncu turunda seçtiği iki kartın üst ve alt eylemlerinden birer tane uygular."
        ),
    },
    {
        "game": "Gloomhaven",
        "source": "Gloomhaven kural kitabı",
        "section": "Saldırı",
        "text": (
            "Bir saldırı yapılırken hedef menzil ve görüş hattı koşullarını sağlamalıdır. "
            "Saldırı hasarı, saldırı değerine çekilen saldırı değiştirici kartının etkisi eklenerek hesaplanır. "
            "Kalkan, gelen hasarı azaltır; zehir ve yara gibi durumlar özel kurallarına göre uygulanır."
        ),
    },
]


class RuleEngine:
    def __init__(self) -> None:
        DATA_DIR.mkdir(exist_ok=True)
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.chunks: list[RuleChunk] = []
        self.load_seed()
        self.load_uploaded_texts()

    def load_seed(self) -> None:
        for index, item in enumerate(SEED_RULES, start=1):
            for sub_index, chunk_text in enumerate(split_chunks(item["text"]), start=1):
                self.add_chunk(
                    RuleChunk(
                        id=f"seed-{index}-{sub_index}",
                        game=item["game"],
                        source=item["source"],
                        section=item["section"],
                        text=chunk_text,
                    )
                )

    def load_uploaded_texts(self) -> None:
        for path in sorted(UPLOAD_DIR.glob("*.txt")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                for sub_index, chunk_text in enumerate(split_chunks(payload["text"]), start=1):
                    self.add_chunk(
                        RuleChunk(
                            id=f"upload-{path.stem}-{sub_index}",
                            game=payload.get("game", "Özel oyun"),
                            source=payload.get("source", path.name),
                            section=payload.get("section", "Yüklenen kural"),
                            text=chunk_text,
                        )
                    )
            except Exception:
                continue

    def add_chunk(self, chunk: RuleChunk) -> None:
        chunk.entities = detect_entities(chunk.text)
        chunk.tokens = set(tokenize(f"{chunk.game} {chunk.section} {chunk.text}"))
        self.chunks.append(chunk)

    def games(self) -> list[str]:
        return sorted({chunk.game for chunk in self.chunks})

    def answer(self, question: str, game: str | None = None) -> dict:
        query_tokens = set(tokenize(question))
        query_entities = detect_entities(question)
        selected = [
            chunk
            for chunk in self.chunks
            if not game or game == "Tümü" or normalize(chunk.game) == normalize(game)
        ]

        scored = []
        for chunk in selected:
            overlap = query_tokens & chunk.tokens
            if not overlap:
                continue
            score = len(overlap) / math.sqrt(max(len(chunk.tokens), 1))
            for label, values in query_entities.items():
                score += 0.25 * len(set(values) & set(chunk.entities.get(label, [])))
            if normalize(chunk.game) in normalize(question):
                score += 0.4
            scored.append((score, chunk, sorted(overlap)))

        scored.sort(key=lambda item: item[0], reverse=True)
        top = scored[:3]

        if not top:
            return {
                "answer": (
                    "Bu soru için güvenilir bir kural parçası bulamadım. "
                    "Oyunun PDF kural kitabından ilgili bölümü yükleyebilir veya soruya oyun adını ekleyebilirsiniz."
                ),
                "confidence": "Düşük",
                "entities": query_entities,
                "sources": [],
            }

        best = top[0][1]
        answer = self.compose_answer(question, best)
        confidence = "Yüksek" if top[0][0] >= 0.9 else "Orta"
        return {
            "answer": answer,
            "confidence": confidence,
            "entities": query_entities,
            "sources": [
                {
                    "game": chunk.game,
                    "section": chunk.section,
                    "source": chunk.source,
                    "text": chunk.text,
                    "score": round(score, 3),
                    "matched_terms": terms,
                    "entities": chunk.entities,
                }
                for score, chunk, terms in top
            ],
        }

    def compose_answer(self, question: str, chunk: RuleChunk) -> str:
        lowered = normalize(question)
        if chunk.game == "Monopoly" and "otel" in lowered:
            return (
                "Kurallara göre bir arsada dört ev olduğunda bu evleri bankaya iade edip "
                "otel bedelini ödeyerek o arsaya otel alabilirsiniz."
            )
        if chunk.game == "Catan" and ("takas" in lowered or "ticaret" in lowered):
            return (
                "Evet. Catan'da ticaret aşamasında sırası gelen oyuncu diğer oyunculara "
                "kaynak kartı takası teklif edebilir; pasif oyuncular kendi aralarında takas yapamaz."
            )
        if chunk.game == "Catan" and ("şehir" in lowered or "ev" in lowered):
            return (
                "Catan'da kendi yerleşiminizi iki buğday ve üç cevher ödeyerek şehre yükseltebilirsiniz. "
                "Yeni yerleşimler için iki yol kesişimi mesafe kuralı geçerlidir."
            )
        if chunk.game == "Gloomhaven" and ("saldır" in lowered or "hasar" in lowered):
            return (
                "Gloomhaven'da saldırı için hedefin menzil ve görüş hattı koşullarını sağlaması gerekir. "
                "Hasar, saldırı değeri ile saldırı değiştirici kartının sonucuna göre hesaplanır."
            )
        return f"{chunk.game} - {chunk.section}: {chunk.text}"


ENGINE = RuleEngine()


HTML = r"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Masa Oyunu Kural Asistanı</title>
  <style>
    :root {
      color-scheme: light;
      --ink: #17211b;
      --muted: #667068;
      --line: #dce3dd;
      --panel: #ffffff;
      --soft: #f5f7f2;
      --brand: #0f766e;
      --brand-2: #b45309;
      --danger: #9f1239;
      --shadow: 0 12px 34px rgba(24, 36, 30, .08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #eef3ef;
      color: var(--ink);
    }
    button, input, select, textarea { font: inherit; }
    .app {
      min-height: 100vh;
      display: grid;
      grid-template-columns: 300px minmax(0, 1fr);
    }
    aside {
      background: #10251f;
      color: #f5fbf7;
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 22px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
    }
    .mark {
      width: 42px;
      height: 42px;
      display: grid;
      place-items: center;
      border-radius: 8px;
      background: #f59e0b;
      color: #10251f;
      font-weight: 900;
      box-shadow: inset 0 -4px rgba(0,0,0,.13);
      flex: 0 0 auto;
    }
    h1 {
      margin: 0;
      font-size: 19px;
      line-height: 1.18;
      letter-spacing: 0;
    }
    .side-copy {
      color: #cbd9d0;
      font-size: 14px;
      line-height: 1.55;
      margin: 0;
    }
    .metric-grid {
      display: grid;
      gap: 10px;
    }
    .metric {
      border: 1px solid rgba(255,255,255,.13);
      border-radius: 8px;
      padding: 12px;
      background: rgba(255,255,255,.06);
    }
    .metric strong { display: block; font-size: 22px; }
    .metric span { color: #cbd9d0; font-size: 13px; }
    .main {
      padding: 26px;
      display: grid;
      gap: 18px;
      align-content: start;
    }
    .toolbar {
      display: flex;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
      min-width: 0;
    }
    .tabs {
      display: inline-flex;
      padding: 4px;
      border: 1px solid var(--line);
      background: var(--panel);
      border-radius: 8px;
      box-shadow: var(--shadow);
    }
    .tab {
      border: 0;
      border-radius: 6px;
      background: transparent;
      padding: 9px 14px;
      cursor: pointer;
      color: var(--muted);
    }
    .tab.active {
      background: #17372e;
      color: #fff;
    }
    .select-wrap {
      display: flex;
      gap: 8px;
      align-items: center;
      color: var(--muted);
      font-size: 14px;
    }
    select, input, textarea {
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fff;
      color: var(--ink);
    }
    select { padding: 10px 34px 10px 11px; }
    .workspace {
      display: grid;
      grid-template-columns: minmax(0, 1.25fr) minmax(340px, .75fr);
      gap: 18px;
      align-items: start;
    }
    .panel {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      min-width: 0;
    }
    .ask-panel { padding: 18px; }
    .question-row {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 10px;
      align-items: stretch;
    }
    textarea {
      width: 100%;
      min-height: 112px;
      resize: vertical;
      padding: 14px;
      line-height: 1.45;
    }
    .primary {
      border: 0;
      border-radius: 8px;
      padding: 0 18px;
      background: var(--brand);
      color: #fff;
      cursor: pointer;
      font-weight: 700;
      min-width: 116px;
    }
    .primary:disabled { opacity: .58; cursor: wait; }
    .examples {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 12px;
    }
    .chip {
      border: 1px solid var(--line);
      border-radius: 999px;
      background: var(--soft);
      color: #334039;
      padding: 8px 11px;
      cursor: pointer;
      font-size: 13px;
    }
    .answer {
      margin-top: 16px;
      padding-top: 16px;
      border-top: 1px solid var(--line);
      display: grid;
      gap: 13px;
    }
    .answer-text {
      font-size: 20px;
      line-height: 1.46;
      margin: 0;
    }
    .badges { display: flex; flex-wrap: wrap; gap: 8px; }
    .badge {
      border-radius: 999px;
      padding: 5px 9px;
      font-size: 12px;
      background: #e8f3ef;
      color: #10584f;
      border: 1px solid #c7e3dd;
    }
    .source-list {
      padding: 0;
      margin: 0;
      list-style: none;
      display: grid;
      gap: 10px;
    }
    .source {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      background: #fbfcfa;
    }
    .source header {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 7px;
      font-size: 13px;
      color: var(--muted);
    }
    .source p {
      margin: 0;
      line-height: 1.48;
      color: #2d3832;
      font-size: 14px;
    }
    .library {
      overflow: hidden;
    }
    .library-header {
      padding: 16px;
      border-bottom: 1px solid var(--line);
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: center;
    }
    h2 {
      margin: 0;
      font-size: 16px;
      letter-spacing: 0;
    }
    .library-body {
      padding: 13px;
      display: grid;
      gap: 10px;
      max-height: calc(100vh - 186px);
      overflow: auto;
    }
    .rule-card {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      background: #fff;
      display: grid;
      gap: 7px;
    }
    .rule-card strong { font-size: 14px; }
    .rule-card span { color: var(--muted); font-size: 12px; }
    .rule-card p { margin: 0; color: #35423b; line-height: 1.42; font-size: 13px; }
    .ingest {
      display: none;
      grid-template-columns: minmax(0, 1fr) 340px;
      gap: 18px;
      align-items: start;
    }
    .ingest.active, .workspace.active { display: grid; }
    .workspace.hidden { display: none; }
    .form-grid {
      padding: 18px;
      display: grid;
      gap: 12px;
    }
    .field {
      display: grid;
      gap: 6px;
      color: var(--muted);
      font-size: 13px;
    }
    .field input, .field textarea { padding: 11px; }
    .field textarea { min-height: 230px; }
    .note {
      margin: 0;
      color: var(--muted);
      line-height: 1.5;
      font-size: 14px;
    }
    .status {
      color: var(--brand-2);
      font-size: 13px;
      min-height: 19px;
    }
    .empty {
      color: var(--muted);
      padding: 18px;
      margin: 0;
    }
    @media (max-width: 920px) {
      .app { grid-template-columns: 1fr; }
      aside { padding: 18px; }
      .workspace, .ingest { grid-template-columns: 1fr; }
      .toolbar { align-items: stretch; flex-direction: column; }
      .question-row { grid-template-columns: 1fr; }
      .primary { min-height: 46px; }
      .library-body { max-height: none; }
    }
  </style>
</head>
<body>
  <div class="app">
    <aside>
      <div class="brand">
        <div class="mark">BG</div>
        <h1>Masa Oyunu Kural Asistanı</h1>
      </div>
      <p class="side-copy">Kural kitabı ve netleştirme metinlerinden kısa, kaynaklı cevaplar üretir. Chunk boyutu 200 token mantığıyla tutulur; faz, eşya ve eylem etiketleriyle arama güçlendirilir.</p>
      <div class="metric-grid">
        <div class="metric"><strong id="chunkCount">0</strong><span>Kural parçası</span></div>
        <div class="metric"><strong id="gameCount">0</strong><span>Oyun</span></div>
      </div>
    </aside>
    <main class="main">
      <div class="toolbar">
        <div class="tabs" role="tablist" aria-label="Görünümler">
          <button class="tab active" data-view="ask">Soru sor</button>
          <button class="tab" data-view="ingest">Veri ekle</button>
        </div>
        <label class="select-wrap">Oyun
          <select id="gameSelect"></select>
        </label>
      </div>

      <section id="askView" class="workspace active">
        <div class="panel ask-panel">
          <div class="question-row">
            <textarea id="question" placeholder="Örn: Ticaret aşamasında diğer oyuncuyla kart takas edebilir miyim?"></textarea>
            <button id="askButton" class="primary">Sor</button>
          </div>
          <div class="examples">
            <button class="chip">En fazla kaç ev kurduğumda otele çevirebilirim?</button>
            <button class="chip">Ticaret aşamasında diğer oyuncuyla kart takas edebilir miyim?</button>
            <button class="chip">Gloomhaven'da saldırı hasarı nasıl hesaplanır?</button>
            <button class="chip">Catan'da 7 gelirse ne olur?</button>
          </div>
          <div id="answer" class="answer" hidden></div>
        </div>
        <section class="panel library">
          <div class="library-header">
            <h2>Kural kütüphanesi</h2>
            <span id="libraryScope" class="badge">Tümü</span>
          </div>
          <div id="library" class="library-body"></div>
        </section>
      </section>

      <section id="ingestView" class="ingest">
        <form id="ingestForm" class="panel form-grid">
          <label class="field">Oyun adı
            <input id="ingestGame" required placeholder="Örn: Ticket to Ride">
          </label>
          <label class="field">Kaynak
            <input id="ingestSource" required placeholder="Örn: Resmi kural kitabı PDF, sayfa 8">
          </label>
          <label class="field">Bölüm
            <input id="ingestSection" required placeholder="Örn: Rota tamamlama">
          </label>
          <label class="field">Kural metni
            <textarea id="ingestText" required placeholder="PDF veya forumdan alınan ilgili kural/netleştirme metnini buraya yapıştırın."></textarea>
          </label>
          <button class="primary" type="submit">Kütüphaneye ekle</button>
          <div id="ingestStatus" class="status"></div>
        </form>
        <section class="panel form-grid">
          <h2>Veri akışı</h2>
          <p class="note">Bu prototip resmi PDF kural kitabı ve BGG forum netleştirmelerini metin olarak indeksler. Sunucu tarafı, yüklenen metni yaklaşık 200 tokenlık kısa parçalara böler ve GAME_PHASE, ITEM, ACTION etiketleriyle geri getirme skorunu artırır.</p>
          <p class="note">Canlı BGG çekimi için ağ izni gerektiğinden bu sürüm güvenli, yerel ve tekrarlanabilir veri girişine odaklanır.</p>
        </section>
      </section>
    </main>
  </div>

  <script>
    const state = { chunks: [], games: [] };
    const gameSelect = document.querySelector("#gameSelect");
    const answerEl = document.querySelector("#answer");
    const libraryEl = document.querySelector("#library");
    const askButton = document.querySelector("#askButton");
    const questionEl = document.querySelector("#question");

    function escapeHtml(value) {
      return value.replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }[char]));
    }

    async function api(path, options) {
      const response = await fetch(path, options);
      if (!response.ok) throw new Error(await response.text());
      return response.json();
    }

    async function refreshLibrary() {
      const data = await api("/api/library");
      state.chunks = data.chunks;
      state.games = data.games;
      document.querySelector("#chunkCount").textContent = state.chunks.length;
      document.querySelector("#gameCount").textContent = state.games.length;
      const current = gameSelect.value || "Tümü";
      gameSelect.innerHTML = ["Tümü", ...state.games]
        .map(game => `<option ${game === current ? "selected" : ""}>${escapeHtml(game)}</option>`)
        .join("");
      renderLibrary();
    }

    function renderLibrary() {
      const selected = gameSelect.value || "Tümü";
      const visible = selected === "Tümü" ? state.chunks : state.chunks.filter(chunk => chunk.game === selected);
      document.querySelector("#libraryScope").textContent = selected;
      if (!visible.length) {
        libraryEl.innerHTML = `<p class="empty">Bu filtrede kural parçası yok.</p>`;
        return;
      }
      libraryEl.innerHTML = visible.map(chunk => `
        <article class="rule-card">
          <strong>${escapeHtml(chunk.game)} / ${escapeHtml(chunk.section)}</strong>
          <span>${escapeHtml(chunk.source)}</span>
          <p>${escapeHtml(chunk.text)}</p>
        </article>
      `).join("");
    }

    async function ask() {
      const question = questionEl.value.trim();
      if (!question) {
        questionEl.focus();
        return;
      }
      askButton.disabled = true;
      askButton.textContent = "Arıyor";
      try {
        const data = await api("/api/ask", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question, game: gameSelect.value })
        });
        const entityBadges = Object.entries(data.entities || {})
          .flatMap(([label, values]) => values.map(value => `<span class="badge">${label}: ${escapeHtml(value)}</span>`))
          .join("");
        const sources = (data.sources || []).map(source => `
          <li class="source">
            <header>
              <strong>${escapeHtml(source.game)} / ${escapeHtml(source.section)}</strong>
              <span>Skor ${source.score}</span>
            </header>
            <p>${escapeHtml(source.text)}</p>
          </li>
        `).join("");
        answerEl.hidden = false;
        answerEl.innerHTML = `
          <p class="answer-text">${escapeHtml(data.answer)}</p>
          <div class="badges">
            <span class="badge">Güven: ${escapeHtml(data.confidence)}</span>
            ${entityBadges}
          </div>
          <ul class="source-list">${sources || "<li class='source'><p>Kaynak bulunamadı.</p></li>"}</ul>
        `;
      } catch (error) {
        answerEl.hidden = false;
        answerEl.innerHTML = `<p class="answer-text">Bir hata oluştu: ${escapeHtml(error.message)}</p>`;
      } finally {
        askButton.disabled = false;
        askButton.textContent = "Sor";
      }
    }

    document.querySelectorAll(".tab").forEach(button => {
      button.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach(tab => tab.classList.remove("active"));
        button.classList.add("active");
        const view = button.dataset.view;
        document.querySelector("#askView").classList.toggle("hidden", view !== "ask");
        document.querySelector("#ingestView").classList.toggle("active", view === "ingest");
      });
    });

    document.querySelectorAll(".chip").forEach(chip => {
      chip.addEventListener("click", () => {
        questionEl.value = chip.textContent;
        ask();
      });
    });

    askButton.addEventListener("click", ask);
    questionEl.addEventListener("keydown", event => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) ask();
    });
    gameSelect.addEventListener("change", renderLibrary);

    document.querySelector("#ingestForm").addEventListener("submit", async event => {
      event.preventDefault();
      const status = document.querySelector("#ingestStatus");
      status.textContent = "Ekleniyor...";
      try {
        const payload = {
          game: document.querySelector("#ingestGame").value.trim(),
          source: document.querySelector("#ingestSource").value.trim(),
          section: document.querySelector("#ingestSection").value.trim(),
          text: document.querySelector("#ingestText").value.trim()
        };
        const data = await api("/api/ingest", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        status.textContent = `${data.created} kural parçası eklendi.`;
        event.target.reset();
        await refreshLibrary();
      } catch (error) {
        status.textContent = error.message;
      }
    });

    refreshLibrary().then(() => {
      questionEl.value = "Ticaret aşamasında diğer oyuncuyla kart takas edebilir miyim?";
      ask();
    });
  </script>
</body>
</html>"""


class AppHandler(BaseHTTPRequestHandler):
    server_version = "BoardGameRuleAssistant/1.0"

    def log_message(self, format: str, *args) -> None:
        return

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self) -> None:
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.send_html()
            return
        if parsed.path == "/api/library":
            self.send_json(
                {
                    "games": ENGINE.games(),
                    "chunks": [
                        {
                            "id": chunk.id,
                            "game": chunk.game,
                            "source": chunk.source,
                            "section": chunk.section,
                            "text": chunk.text,
                            "entities": chunk.entities,
                        }
                        for chunk in ENGINE.chunks
                    ],
                }
            )
            return
        if parsed.path == "/ask":
            params = parse_qs(parsed.query)
            question = params.get("q", [""])[0]
            game = params.get("game", ["Tümü"])[0]
            self.send_json(ENGINE.answer(question, game))
            return
        self.send_error(404)

    def do_POST(self) -> None:
        try:
            if self.path == "/api/ask":
                payload = self.read_json()
                question = str(payload.get("question", "")).strip()
                game = str(payload.get("game", "Tümü")).strip() or "Tümü"
                if not question:
                    self.send_json({"error": "Soru boş olamaz."}, 400)
                    return
                self.send_json(ENGINE.answer(question, game))
                return

            if self.path == "/api/ingest":
                payload = self.read_json()
                game = str(payload.get("game", "")).strip()
                source = str(payload.get("source", "")).strip()
                section = str(payload.get("section", "")).strip()
                text = str(payload.get("text", "")).strip()
                if not all([game, source, section, text]):
                    self.send_json({"error": "Oyun, kaynak, bölüm ve metin alanları zorunludur."}, 400)
                    return

                safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", normalize(f"{game}-{section}")).strip("-")
                target = UPLOAD_DIR / f"{safe_name or 'rules'}-{len(list(UPLOAD_DIR.glob('*.txt'))) + 1}.txt"
                target.write_text(
                    json.dumps(
                        {"game": game, "source": source, "section": section, "text": text},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

                created = 0
                for sub_index, chunk_text in enumerate(split_chunks(text), start=1):
                    ENGINE.add_chunk(
                        RuleChunk(
                            id=f"upload-{target.stem}-{sub_index}",
                            game=game,
                            source=source,
                            section=section,
                            text=chunk_text,
                        )
                    )
                    created += 1
                self.send_json({"ok": True, "created": created})
                return

            self.send_error(404)
        except Exception as exc:
            self.send_json(
                {
                    "error": html.escape(str(exc)),
                    "trace": traceback.format_exc(limit=2),
                },
                500,
            )


def main() -> None:
    httpd = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"Masa Oyunu Kural Asistanı: http://{HOST}:{PORT}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
