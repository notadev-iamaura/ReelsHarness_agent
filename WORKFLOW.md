# 프로젝트 진행 기록과 재개

`workflow.py`는 단계별 산출물을 확인하고 작업 폴더에 기록한다. 편집 명령과 판단은 에이전트가 수행한다. 원본, 프로젝트, 진행 기록, 캐시, 검수 자료는 모두 엔진과 공개 저장소 밖의 같은 비공개 작업 폴더에 둔다. 이름이 같은 이전 파일은 덮어쓰지 않는다.

## 시작

저장소 루트에서 아래와 같이 실행한다. `WORK`에는 기존 비공개 폴더를 지정한다.

```sh
WORK=../job
python -B workflow.py init "$WORK/run.json" --mode new
python -B storyboard.py scan "$WORK/scan.json" "$WORK/input.mp4"
python -B workflow.py record "$WORK/run.json" scan scan.json
python -B workflow.py resume "$WORK/run.json"
```

등록할 파일명은 진행 기록의 부모 폴더 기준 상대 경로다. 단계별 명령 성공 후에만 `record`를 실행한다. 원본까지 포함해 파일 해시를 확인하므로 등록된 파일은 보존한다. 스캔 결과를 `brief.json`에 복사해 대사와 기획을 작성하고 편집 초안은 `edit.json`에 복사해 정밀 편집한다.

| 단계 | 등록할 파일 예시 | 확인 사항 |
|---|---|---|
| scan | scan.json | 원본 위치와 해시 |
| boards | boards/review.json | 스캔 원본, 대사 검토, A/B/C 이미지와 PDF |
| choose | selected.json | 사용자가 선택했거나 명시적으로 위임한 안, 원문과 출처 |
| seed | raw.json | 선택 ID와 장면·자막·가림 영역의 연결 |
| snapshot | base.json | 검증한 편집표, 프로젝트 ID, 엔진 버전 |
| render | result.mp4 | 동일 프로젝트의 MP4, 보고서, SRT |
| qa | qa.json | 해당 MP4와 보고서에 대한 기술·내용 검수 통과 |
| pack | private.zip | 임시 폴더에서 복원해 편집표와 보고서 재대조 |

- `new`는 기획안 제시 후 `awaiting_choice=true`이면 선택을 기다린다. 기획만 요청받은 경우 여기서 끝낸다.
- `delegated`는 사용자가 선택을 위임했을 때 쓴다. 위 단계는 동일하며 에이전트가 선택하고 실제 선택안을 기록한다.
- `direct`는 사용자가 방향을 이미 지정한 작업에서 `snapshot`으로 시작한다.
- `revision`은 `base parent.json`, `snapshot child.json`, `render result.mp4`, `verify before.mp4`, `qa qa.json`, `pack private.zip` 순이다. `base`에는 원본과 연결한 기존 체크포인트를 등록한다. `verify`는 같은 해상도의 이전 MP4와 새 MP4를 자동으로 비교한다.

## 복원 및 분기

```sh
python -B workflow.py resume "$WORK/run.json"
python -B workflow.py fork "$WORK/run.json" "$WORK/retry.json" --through snapshot
```

진행 기록의 스키마 버전은 1이다. 작업 ID, 모드, 엔진 해시, 단계별 파일 경로·SHA-256과 연결 ID를 저장한다. `resume`은 파일을 다시 대조하고 완료 단계 `completed`, 다음 단계 `next`, 유효한 산출물 경로 `artifacts`, 연결된 ID `links`를 반환한다. `next=null`이면 끝난 작업이다. `problem`이 있으면 종료 코드 1과 함께 최초 누락·변경 단계를 돌려준다. 그 경우 먼저 동일 파일을 복구하거나 마지막 정상 단계까지 `fork`하고 이후 산출물을 새 이름으로 만든다. 초기화 지점은 `--through init`이다. 이전 기록은 바꾸지 않는다.

새 대화나 장비에서는 같은 버전의 엔진과 같은 상대 경로의 작업 폴더가 필요하다. `run.json`은 원본과 결과물 자체를 포함하지 않는다. `pack.py`의 ZIP만 있으면 원본을 별도로 재연결한 뒤 `revision`을 시작한다. 사용자 선택 여부나 영상의 실제 내용은 재생과 대화로 확인해야 한다.

가족 영상은 새 scan에 --story를 붙인다. 발굴에서 넘어온 scan.json은 다시 만들지 않는다. [근거와 시안 비교](.agents/skills/edit-reels/references/story.md)를 마치고 boards 단계의 comparison.json을 review.json 옆에 유지한다. 선택 뒤 seed의 story가 선택한 안과 일치하는지 검증한다.
