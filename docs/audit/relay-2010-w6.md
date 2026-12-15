# 릴레이 검증 증거 기록 양식 (2010 w6, T3)

## 목적
- 릴레이 작업 완료를 주장할 때 필요한 증거를 빠짐없이 남긴다.
- "완료"와 "제출 대기(pending)"를 구분해 착지 여부를 오인하지 않게 한다.
- 비밀값(키·토큰·비밀번호)은 어떤 경우에도 기록하지 않는다. 이름만 언급한다.

## 1. 작업 식별
- 사이클/워커: 예) 2010 / w6
- 태스크: 예) T3
- 작업 폴더: 예) ~/workspace/hark-empire-relay-w6-2010
- 기준 커밋(시작점): `git log --oneline -1` 출력 그대로
- 허용 경로: 작업 지시에 적힌 경로만 (예: docs/audit/, govern/ops-requests/)
- 변경 파일 목록: 추가/수정/삭제 구분해 전부 나열 (Add-Only면 추가만 명시)

## 2. 검증 명령과 출력
- 테스트 명령 원문: 그대로 복사해 적는다. 줄임·생략 금지.
  - 예) `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py`
- 테스트 결과 핵심 줄: 통과/실패/건너뜀 수와 소요 시간을 출력에서 그대로 옮긴다.
  - 예) `1052 passed in 12.34s` (기준선과 다르면 차이 이유를 한 줄로 적는다)
- 정적 검사 명령 원문:
  - 예) `~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests`
- 정적 검사 결과: `All checks passed!` 또는 오류 코드·위치를 그대로 적는다.
- 실패 시: 실패한 명령, 종료 코드, 핵심 오류 줄을 적고 "failed"로 보고한다.
  통과한 것처럼 고쳐 쓰지 않는다.

## 3. 커밋과 패치 해시
- 커밋 해시: `git rev-parse HEAD` 전체 해시 또는 짧은 해시+제목.
- 커밋 제목: 태스크·사이클·워커가 드러나게 적는다.
- 패치 파일 경로: 예) ~/workspace/relay-2010-w6.patch
- 패치 생성 명령: 예) `git format-patch -1 --stdout > ~/workspace/relay-2010-w6.patch`
- 패치 크기(바이트)와 파일 수: `wc -c` 결과로 적는다.
- 패치 해시(선택): `sha256sum` 결과를 적으면 전달 중 변조를 확인할 수 있다.

## 4. pending 구분 (중요)
- pending: 패치를 만들었거나 업로드했지만 저장소에 아직 착지(머지)되지 않은 상태.
- 착지 완료: 원격 저장소 기본 브랜치에서 해당 커밋/내용을 직접 확인한 경우만.
- 업로드 응답 id가 있어도 착지가 아니다. id와 pending 여부를 따로 적는다.
- 체크포인트 기록은 증거 기록일 뿐, 착지 증거로 쓰지 않는다.
- 보고 문장 예: "업로드 id 123, pending (착지 미확인)" / "머지 확인, 커밋 abc1234".

## 5. 미검증·남은 일
- 실행하지 못한 검증은 "미검증"으로 적고 이유를 한 줄로 남긴다.
- 상위 퍼센트(%)는 이번 실행에서 재측정하지 않았으면 적지 않는다.
- 다음 담당자가 이어받을 항목을 한 줄씩 적는다.

## 6. 기록 예시 (형식만, 실제 값 아님)
- 파일: docs/audit/relay-2010-w6.md (추가 1개)
- pytest: 1052 passed
- ruff: All checks passed!
- 커밋: <해시> docs(audit): ...
- 패치: ~/workspace/relay-2010-w6.patch, pending (업로드 전)
