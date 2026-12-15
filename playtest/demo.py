from datetime import timedelta

from sqlalchemy import select

from .models import Issue, IssueEvent, Report, utc_now

DEMO_ISSUES = [
    {"id": "1865a8b3-6177-4d85-9d6d-432ca00a0001", "title": "Envanter açılınca oyun donuyor", "description": "Envanter menüsü açılınca ekran ve kontroller donuyor. Çanta açma adımı sorunu tetikliyor.", "status": "resolved", "first_build": "1.1.0", "fixed_build": "1.2.0"},
    {"id": "1865a8b3-6177-4d85-9d6d-432ca00a0002", "title": "Envanter kapatılınca eşya kayboluyor", "description": "Envanter kapanınca yeni alınan eşya listeden siliniyor. Oyun ve kontroller çalışmaya devam ediyor.", "status": "open", "first_build": "1.2.0", "fixed_build": None},
    {"id": "1865a8b3-6177-4d85-9d6d-432ca00a0003", "title": "Kayıt yüklenince ayarlar sıfırlanıyor", "description": "Kayıt dosyası yüklendiğinde grafik ayarları varsayılana dönüyor.", "status": "open", "first_build": "1.1.0", "fixed_build": None},
    {"id": "1865a8b3-6177-4d85-9d6d-432ca00a0004", "title": "Harita açıldığında ses kesiliyor", "description": "Harita ekranını açmak arka plan müziğini kesiyor. Haritayı kapatınca müzik geri geliyor.", "status": "open", "first_build": "1.2.0", "fixed_build": None},
]

DEMO_REPORTS = [
    ("Çantayı açınca ekran kilitleniyor", "Çanta ekranını açınca karakter hareket etmiyor. Ekran olduğu yerde kalıyor ve hiçbir tuş çalışmıyor.", "1.3.0", "Windows"),
    ("Aldığım eşya çantadan silindi", "Menüyü kapatınca az önce topladığım eşya kayboluyor. Diğer kontroller çalışıyor.", "1.2.0", "Linux"),
    ("Haritayı açınca müzik gidiyor", "Harita açılır açılmaz ses kesiliyor. Haritadan çıkınca arka plan müziği geri geliyor.", "1.3.0", "Windows"),
]


def seed(session):
    if session.scalar(select(Issue.id).limit(1)) or session.scalar(select(Report.id).limit(1)):
        return
    now = utc_now()
    for index, data in enumerate(DEMO_ISSUES):
        issue = Issue(**data, created_at=now - timedelta(days=6 - index))
        session.add(issue)
        session.flush()
        session.add(IssueEvent(issue_id=issue.id, kind="created", build=issue.first_build, created_at=issue.created_at))
        if issue.fixed_build:
            session.add(IssueEvent(issue_id=issue.id, kind="resolved", build=issue.fixed_build,
                                   created_at=now - timedelta(days=2)))
    for index, (title, description, build, platform) in enumerate(DEMO_REPORTS, start=1):
        report_id = f"5483b5d2-60fe-4291-94b3-423c7237000{index}"
        session.add(Report(id=report_id, request_key=report_id, title=title, description=description,
                           build=build, platform=platform, created_at=now - timedelta(minutes=index * 8)))
