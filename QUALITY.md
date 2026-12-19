# 검수 및 인수인계

아래 예시는 신뢰하는 엔진 폴더를 E로 지정하고 별도 비공개 작업 폴더에서 실행한다. 완성본 MP4와 같은 이름의 .report.json 및 .srt, 원본을 유지한다. 시안과 게시본은 각각 검토한다.

## 검수

```sh
python -B "$E/quality.py" template base.json final.mp4 --out review.json
# 실제 재생과 원본 대조를 마친 검수자가 review.json에 결과를 기록한다.
python -B "$E/quality.py" check base.json final.mp4 --review review.json --independent --out qa.json
```

- 빈 양식은 미검수 상태다. project와 sha256은 자동으로 묶인 편집표 및 MP4의 식별값이다. 수정된 결과물에는 새 양식을 쓴다.
- editor와 reviewer에는 실제 작업자 또는 실행 ID를 적는다. 별도 검수자가 있는 경우에만 `--independent`를 지정한다. 이 옵션은 서로 다른 ID를 요구하며, 실행자의 신원은 총괄이 실행 기록으로 대조한다.
- 검수자가 처음부터 끝까지 실제 재생한 뒤 원본과 비교한다. checks의 각 항목을 만족하면 true, 문제가 있으면 false로 기록한다. 확인하지 못한 항목은 null로 둔다. 대사나 가림 대상이 없으면 해당 사실을 확인하고 evidence에 남긴다.
- evidence에는 확인한 구간과 판단 근거, 필요한 수정 사항을 기록한다. decision은 approve 또는 revise다. 허위 점수나 기본 통과값을 채우지 않는다.

| 필수 항목 | 확인 내용 |
|---|---|
| playback | 시작과 마지막 동작을 포함한 전체 재생 |
| privacy | 인물 노출과 개인정보 |
| dialogue | 원문·화자·대사 누락 |
| masks | 움직임 전 구간에서 실제 가림 효과 |
| sync | 자막과 발화의 일치 |
| legibility | 화면 잘림과 글자 가독성 |
| brief | 선택한 장면·순서·필수 표기와 수정 범위 |

평가 점수는 hook 20점, story 20점, dialogue 20점, framing 15점, sound 10점, ending 15점이 각각 상한이다. 각 항목은 0부터 상한까지의 정수다. 점수는 비교 자료로 쓴다. 필수 항목이 누락되거나 실패하면 점수와 무관하게 통과할 수 없다.

검수 결과의 technical은 원본 해시, 기획에 연결된 제약, 체크포인트, 최종 렌더 보고서, 실제 MP4의 프레임·화면비·음성 길이·디코딩, SRT를 대조한다. content에는 검수자의 판단이 남는다. 두 단계가 모두 통과하고 검수자가 승인해야 passed가 true다. 실패 보고서는 종료 코드 1로 남긴다. 부분 수정은 agent.py verify도 따로 실행한다.

## 역할별 전달

```sh
python -B "$E/handoff.py" spec
python -B "$E/handoff.py" create editor --actor "$EDITOR_ID" \
    --input brief=selected.json --output checkpoint=base.json \
    --output video=final.mp4 --output report=final.report.json --out edited.json
python -B "$E/handoff.py" verify edited.json
python -B "$E/handoff.py" create reviewer --actor "$REVIEWER_ID" \
    --input checkpoint=base.json --input video=final.mp4 \
    --input report=final.report.json --output qa=qa.json --out reviewed.json
python -B "$E/handoff.py" verify reviewed.json
```

spec의 역할별 필수 입력·출력과 완료 조건을 확인한다. 단순 파일 목록부터 결과 검수까지 실제 수행한 역할만 기록한다. editor의 brief는 선택한 기획 또는 확정한 편집 요청이다. 티켓은 프로젝트 루트에 새 파일명으로 저장한다. 모든 증빙은 그 아래의 개별 파일이어야 한다. 수신 단계에서 verify로 참조 파일 해시와 티켓 식별값을 재확인한다. 검수 인계는 해당 버전에 대한 승인 결과와 검수자 ID가 일치할 때만 가능하다. 해시는 변경 탐지용이다. 작업자의 실제 수행과 콘텐츠 판단은 총괄이 확인한다. 외부 전송과 게시를 수행하지 않는다.
