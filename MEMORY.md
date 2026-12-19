# 비공개 수정 기록

수정 결과와 사용자 요청이 일치하는지 검수한 후 실제 요청 한 건을 기록한다. 명령은 에이전트가 실행한다. DB는 엔진 폴더 밖의 비공개 위치에 둔다. 영상 파일을 저장하지 않지만 자막과 수정 사유가 들어갈 수 있으므로 공개하거나 공유하지 않는다.

```sh
python -B feedback.py add "$DB" "$W/base.json" "$W/child.json" \
  --project "$PROJECT_ID" --reason "이번 영상만 자막을 조금 더 크게"
python -B feedback.py list "$DB" --project "$PROJECT_ID"
python -B feedback.py list "$DB" --scope preference
python -B feedback.py cancel "$DB" "$ENTRY_ID"
python -B feedback.py list "$DB" --all
```

- DB 이름은 .sqlite로 끝나야 한다. 처음 등록할 때 파일을 소유자 전용으로 생성한다. 프로젝트 ID에는 분기해도 유지되는 내부 식별자를 쓴다. 생략하면 원본 해시 목록에서 계산하므로 같은 원본의 다른 기획에는 별도 ID를 지정한다.
- 기본 범위는 once다. 다른 영상에도 계속 적용하라는 사용자 의도가 명확한 경우에만 --scope preference를 쓴다. 이유를 추측하지 않는다. 자동 제작 과정의 수정은 사용자의 선호로 수집하지 않는다.
- 기준과 수정본은 agent.py의 원본 체크포인트와 apply로 생성한 직계 자식이다. 프로젝트 버전 해시와 실제 변경 내역을 대조해 대상, 이전 값과 이후 값, 사유, 프로필, UTC 시각을 저장한다. 이 검사는 렌더링 검수를 대체하지 않는다.
- 같은 프로젝트와 기준·수정 버전 조합의 재시도는 기존 ID를 반환한다. 잘못 입력한 사유나 범위는 취소한 뒤 다시 등록한다. 취소 이력은 --all에서만 보이며 영상이나 편집표를 되돌리지 않는다.
