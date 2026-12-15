# 운영 요청 메모 (relay-1807 w6)

- 날짜: 2026-12-15
- 요청: 릴레이 업로드에서 `.github/` 경로가 차단되므로, T4 허용 경로에 적힌 `.github/ci/ui/`와 실제 업로드 가능 경로(`scripts/`·`tests/`·`docs/`·`govern/`·`README.md`)가 어긋나는 점을 소유자가 정리해 주세요.
- 근거: 2026-12-15 1757 사이클 T4 업로드가 `.github/ci/ui/...` 경로로 400(path_not_allowed)을 받았고, 체크리스트를 `scripts/shot.py` 주석으로 옮겨서야 접수됐습니다.
- 제안: 허용 경로 표기를 실제 업로드 규칙과 맞추거나, `.github/ci/ui/`만 예외로 열어 주세요.
