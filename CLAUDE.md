# HardForge — Claude Code notları

Yeni oturumda önce `HANDOFF.md` (durum, kurulum, sıradaki işler), sonra `docs/ROADMAP.md` ve `docs/LLM_PROTOCOL.md` oku.

- Kullanıcıyla Türkçe konuş; kaynak kod dışındaki çıktılar kısa ve token-verimli olsun.
- Adım adım ilerle, onay noktalarında dur; ilerlemeyi git'e commit'le.
- Kurulum (KiCad 9, Java 21, xvfb, Freerouting 1.9.0): `HANDOFF.md` başındaki komutlar + `hardforge route-install`.
- Testler: `python -m pytest -q` (rota testi ~2 dk; xdist yok).
