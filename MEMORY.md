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

## 장기 취향 후보와 승인

```sh
python -B feedback.py candidates "$DB"
python -B feedback.py approve "$DB" "$CANDIDATE_ID" \
  --settings "$W/user-preferences.json" --out "$W/preferences-v2.json"
```

- 취소되지 않은 preference 기록에서 서로 다른 프로젝트 및 기준본 두 개 이상에 걸쳐 반복된 대사 자막의 크기·위치·색만 장기 후보로 계산한다. 가족과 체험단을 구분한다. 개별 대사 원문과 장면별 좌표, 표시 여부 등은 공통 설정으로 옮기지 않는다.
- evidence에서 실제 이유와 취소된 항목을 확인한다. 부족한 근거는 insufficient, 값이 다른 선호가 함께 남으면 conflict, 모두 취소되면 cancelled로 표시한다. 충돌은 사용자 의도를 확인한 후 폐기할 기록만 cancel 처리한다.
- ready는 제안 가능 상태다. 사용자가 프로필 변경을 승인한 경우에만 해당 ID로 approve를 실행한다. 근거가 달라지거나 충돌하면 적용을 차단한다. 승인 시 기존 파일과 기존 작품을 유지하고 새 파일에만 반영한다. 다음 신규 작업부터 preferences.py의 --settings에 해당 경로를 사용한다. 승인 후 기록을 취소해도 기존 설정 파일은 바뀌지 않는다.

## 완성본 사례

```sh
python -B feedback.py remember "$DB" "$W/child.json" "$W/result.mp4" "$W/qa.json" \
  --reason "첫 동작을 가리지 않아 표정이 잘 보임" --tags 도입 고정구도
python -B feedback.py search "$DB" "도입 static" --profile family
```

실제 완성본과 승인된 QA, 렌더 보고서까지 대조한 후 재사용할 구체적 근거가 있는 사례만 기록한다. 기획 장면명·연출, 실제 자막 종류·노출 시간, 구도·움직임·전개 순서와 검수 점수를 검색할 수 있다. 인물이나 대사의 원문을 태그에 넣지 않는다. --analytics에 analytics.py의 관측 기록을 전달하면 해당 편집표와 완성 MP4가 모두 일치하는 게시물의 최근 관측치만 연결한다. 관측치가 없는 품질 우수 사례를 흥행 실적으로 해석하지 않는다. 검색은 공백으로 구분한 모든 단어를 포함한 최신 20건을 보여준다.
