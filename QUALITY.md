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

## 역할 배정 및 실행 기록

작업별로 `new`(신규 제작), `direct`(방향 확정), `revision`(부분 수정), `discovery`(소재 발굴), `planning`(기획), `copy`(문안), `analysis`(성과), `files`(정리) 중 하나를 고른다. 개인정보 가림 또는 화자 판별이 까다로운 직접 제작·수정에는 `--risk high`로 원본 점검을 먼저 배정한다. 기획 선택과 하위 역할 실행 권한은 별개다.

`plan`은 작업 순서와 기본 모델을 제시한다. 사용자가 하위 에이전트 사용을 요청했을 때만 `--delegate`를 쓴다. 기본 모드는 총괄이 필요한 역할을 직접 수행하고 독립 검수를 주장하지 않는다. 위임한 영상 제작·수정에는 별도 검수자가 필요하다. 실행 호스트는 `next`가 알려준 역할의 입력과 지침만 전달하고 실제 호출 결과를 확인한다. 아래는 위임이 허용된 직접 제작 예시다.

```sh
python -B "$E/dispatch.py" plan direct --delegate --out dispatch.json
python -B "$E/dispatch.py" next dispatch.json
# 편집 완료 후 호스트의 실행자 ID와 실행 ID, 검증한 인수인계 티켓을 연결한다.
python -B "$E/dispatch.py" receipt dispatch.json editor --ticket edited.json \
    --actor "$EDITOR_ID" --run "$EDITOR_RUN" --out edit-run.json
python -B "$E/dispatch.py" next dispatch.json --receipt editor=edit-run.json
# 별도 검수자가 앞 절의 --independent 검수와 티켓 생성을 마친 뒤 기록한다.
python -B "$E/dispatch.py" receipt dispatch.json reviewer --ticket reviewed.json \
    --actor "$REVIEWER_ID" --run "$REVIEWER_RUN" --out review-run.json
python -B "$E/dispatch.py" verify dispatch.json \
    --receipt editor=edit-run.json --receipt reviewer=review-run.json
```

모든 기록은 같은 작업 루트에 둔다. `--receipt`는 계획 순서대로 완료한 역할만 전달한다. 호출 실패, 검수 반려, 증빙 누락이면 완료로 기록하지 않는다. 검증 시 작업 계획, 역할 설정, 티켓 및 참조 파일, 편집자와 검수자의 ID, 실제 검토한 편집 버전을 대조한다. 독립 검수에는 서로 다른 실행 ID와 실행자 ID가 모두 필요하다. `verified`는 전달된 실행 기록과 파일의 일치 여부다. Python 명령이 모델을 호출하거나 호스트의 실행 기록을 자동으로 조회하지 않는다.

## 측정값으로 모델과 추론 강도 선택

위임과 대안 모델 사용을 모두 허용받았고 호스트에서 지원 여부를 확인한 경우에만 `--policy`를 추가한다. 정책 파일은 비공개 작업 루트의 별도 버전으로 보관한다. 예를 들어 문안 작성은 다음과 같이 계획한다.

```sh
python -B "$E/dispatch.py" plan copy --delegate --policy model-policy.json --out dispatch.json
python -B "$E/dispatch.py" next dispatch.json
```

정책 형식은 아래와 같다. 숫자와 실행 ID는 형식 설명용 가상 값이다. 비용이나 권한을 추측해 채우지 않는다.

```json
{
  "cost_unit": "credits",
  "min_samples": 5,
  "allowed": {
    "growth": [
      {"model": "gpt-6.3-astra", "reasoning_effort": "high"},
      {"model": "gpt-6.3-astra", "reasoning_effort": "medium"}
    ]
  },
  "samples": [
    {"execution": "demo-1", "task": "copy", "role": "growth", "risk": "normal",
     "model": "gpt-6.3-astra", "reasoning_effort": "high",
     "success": true, "quality": 87, "cost": 3}
  ]
}
```

- 해당 계획의 각 역할에 실제 허용된 모델과 강도 조합만 명시한다. 기존 기본 조합도 허용 목록에 있어야 한다. 기본 조합을 허용하지 않으면 계획 생성을 중단한다.
- 동일한 작업 유형·역할·위험도에서 실제 수행한 실행 ID와 성패, 같은 기준으로 평가한 품질 점수(0~100), 단일 단위의 실측 비용을 기록한다. 실패를 포함한 각 시도를 한 번씩 집계한다. 중복 ID, 비용 단위 혼용, 잘못된 측정값은 거부한다.
- 기본 최소 표본은 조합당 5회이며 2회 이상으로 지정할 수 있다. 측정값이 하나라도 빠진 조합이나 성공 기록이 없는 조합은 비교에서 제외한다. 고위험 작업이나 기본 조합의 근거가 부족한 경우에는 기존 설정을 유지한다.
- 기본 조합 이상의 성공률과 평균 품질을 모두 충족하면서 시도당 평균 비용이 더 낮은 조합 중 가장 저렴한 것을 선택한다. 계획의 `selection`에 근거와 요약 통계가 남는다. 절감 효과는 이후 실측으로 확인한다.
- 계획 이후 정책이 바뀌면 `next`와 `verify`에서 변경을 검출한다. 기존 진행 기록은 원래의 정책 파일과 보관하고 새 정책에는 새 계획을 만든다. 정책 선택은 배정안일 뿐이고 실제 사용한 모델과 비용은 호스트 기록을 확인한다.

## 가족 영상의 행동 검수

선택한 시안에 story가 있으면 template의 watch로 행동별 최종 컷 시각을 확인한다. [장면 검수](.agents/skills/edit-reels/references/story.md) 항목을 실제로 확인하고 시간과 근거를 기록한다. 기획 비교 점수와 별도로 한 항목이라도 미확인이면 통과하지 않는다.
