import argparse
import os

from playtest.demo import DEMO_ISSUES
from playtest.matching import local_matches, model_client, openai_matches, rank

# Authored examples separate from the three inbox reports. Expected labels are manually assigned.
CASES = [
    ("Çantada ekran tepkisiz", "Çantayı açtığımda görüntü dondu, klavye de çalışmıyor.", 1),
    ("Inventory freeze", "Opening the backpack leaves the frame frozen and controls stop responding.", 1),
    ("Toplanan zırh listede yok", "Çantayı kapatıp tekrar bakınca yeni zırh siliniyor, gezmeye devam edebiliyorum.", 2),
    ("Item disappears on closing backpack", "After closing the inventory, the collected item is missing.", 2),
    ("Grafikler eski haline geliyor", "Bir slot seçip kayıt yükleyince grafik ayarları baştaki değerlerine dönüyor.", 3),
    ("Mini haritada sessizlik", "Mini haritayı açınca müzik gidiyor, çıkınca parça devam ediyor.", 4),
    ("Kayıt menüsüne tıklayınca çöküyor", "Daha slot seçmeden masaüstüne atıyor. Grafik ayarlarım değişmedi.", None),
    ("Çanta simgesi ters çiziliyor", "Çanta ekranı açılıyor ve kontroller çalışıyor. Sadece simge ters dönmüş.", None),
    ("Kontrolcü titreşimi kesilmiyor", "Linux'ta titreşim açık kalıyor. Kumandanın bağlantısını kesince durdu.", None),
    ("Başlangıç yazısı taşıyor", "Ultrawide ekranda ana menüde başlık logonun üstüne çıkıyor.", None),
]


def evaluate(name, search):
    hits = matches = false_positives = unrelated = 0
    for title, description, expected in CASES:
        candidates = search({"title": title, "description": description, "build": "1.3.0", "platform": "Windows"})
        if expected is None:
            unrelated += 1
            false_positives += bool(candidates)
        else:
            matches += 1
            hits += DEMO_ISSUES[expected - 1]["id"] in candidates[:3]
    print(f"{name:18} recall@3 {hits}/{matches} | unrelated reports with a suggestion {false_positives}/{unrelated}")


def main():
    parser = argparse.ArgumentParser(description="Evaluate candidate matching on labeled demo reports.")
    parser.add_argument("--openai", action="store_true", help="Run a live model comparison using OPENAI_API_KEY.")
    args = parser.parse_args()
    evaluate("Keyword baseline", lambda report: [item[1] for item in rank(report, DEMO_ISSUES)[:3]])
    evaluate("Local aliases", lambda report: [item["issue_id"] for item in local_matches(report, DEMO_ISSUES)])
    if args.openai:
        token = os.getenv("OPENAI_API_KEY", "").strip()
        if not token:
            parser.error("--openai requires OPENAI_API_KEY")
        with model_client(token) as client:
            evaluate("OpenAI reranking", lambda report: [item["issue_id"] for item in openai_matches(report, DEMO_ISSUES, client)])


if __name__ == "__main__":
    main()
