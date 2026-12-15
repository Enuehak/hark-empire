# 패치 롤백·되돌리기 점검표 (릴레이 2010 w5, T3)

## 목적
- 적용한 패치가 문제를 일으킬 때 안전하게 되돌리는 절차를 정리한다.
- 파괴적 명령은 마지막 수단으로만 쓰고, 먼저 백업 브랜치를 만든다.
- 비밀값은 어떤 명령·로그·문서에도 적지 않는다.

## 1. 되돌리기 전 확인
- [ ] 현재 브랜치와 HEAD를 확인한다: `git branch --show-current`
- [ ] 최근 커밋 목록을 확인한다: `git log --oneline -10`
- [ ] 작업 트리 상태를 확인한다: `git status --short`
- [ ] 되돌릴 패치의 커밋 해시를 정확히 기록한다: `git show --stat <해시>`
- [ ] 해당 패치가 바꾼 파일 목록을 확인한다: `git diff --name-only <해시>^ <해시>`
- [ ] 미커밋 변경이 있으면 먼저 보관한다: `git stash push -m "rollback-backup"`
- [ ] 보관한 stash 목록을 확인한다: `git stash list`

## 2. 백업 만들기
- [ ] 현재 HEAD에 백업 브랜치를 만든다: `git branch backup-before-rollback`
- [ ] 백업 브랜치가 생겼는지 확인한다: `git branch --list "backup-*"`
- [ ] 패치 파일을 따로 저장한다: `git format-patch -1 <해시> --stdout > /tmp/rollback.patch`
- [ ] 저장한 패치 크기를 확인한다: `wc -c /tmp/rollback.patch`

## 3. 되돌리기 방법 선택
- [ ] 이미 공유된 커밋이면 revert를 쓴다: `git revert --no-edit <해시>`
- [ ] 여러 커밋이면 범위를 지정한다: `git revert --no-edit <시작해시>^..<끝해시>`
- [ ] 아직 적용 전 패치이면 적용을 취소한다: `git am --abort`
- [ ] cherry-pick 충돌 중이면 취소한다: `git cherry-pick --abort`
- [ ] rebase 충돌 중이면 취소한다: `git rebase --abort`
- [ ] merge 충돌 중이면 취소한다: `git merge --abort`
- [ ] 특정 파일만 되돌릴 때는 경로를 지정한다: `git checkout <해시>^ -- <파일경로>`
- [ ] 특정 파일만 되돌린 뒤 상태를 본다: `git status --short`
- [ ] 로컬 전용 커밋만 되돌릴 때는 soft reset을 우선한다: `git reset --soft HEAD~1`
- [ ] hard reset은 백업 후에만 쓴다: `git reset --hard backup-before-rollback`

## 4. 충돌 처리
- [ ] 충돌 파일 목록을 확인한다: `git diff --name-only --diff-filter=U`
- [ ] 충돌 내용을 직접 열어 어느 쪽을 남길지 정한다.
- [ ] 수정한 파일을 스테이징한다: `git add <파일경로>`
- [ ] revert를 이어간다: `git revert --continue`
- [ ] 도저히 안 되면 revert 자체를 취소한다: `git revert --abort`

## 5. 되돌린 뒤 검증
- [ ] 로그에서 되돌리기 커밋을 확인한다: `git log --oneline -5`
- [ ] 작업 트리가 깨끗한지 확인한다: `git status --short`
- [ ] 테스트를 다시 돌린다: `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py`
- [ ] 정적 검사를 다시 돌린다: `~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests`
- [ ] 테스트 수치가 기준선과 같은지 비교한다.
- [ ] 실패하면 백업 브랜치와 비교한다: `git diff backup-before-rollback --stat`

## 6. 마무리
- [ ] 되돌린 이유와 커밋 해시를 체크포인트에 기록한다.
- [ ] pending 패치는 착지 완료라고 말하지 않는다.
- [ ] 백업 브랜치는 검증이 끝난 뒤에만 지운다: `git branch -d backup-before-rollback`
- [ ] stash를 복원할 때는 먼저 목록을 확인한다: `git stash list`
- [ ] stash 복원은 한 번만 한다: `git stash pop`
- [ ] 최종 상태를 한 번 더 확인한다: `git status`
