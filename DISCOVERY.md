# 소재 발굴 기준 운영

수집기가 넘긴 비공개 자료 목록을 작게 나누고, 검토한 영상과 사진은 다음 배치에서 건너뛴다. 검토할 장면과 대사는 에이전트가 판단한다. 이 모듈은 iCloud와 Drive에 접속하거나 모델·예약·게시 작업을 실행하지 않는다. 원본과 작업 폴더는 Git 저장소 밖에 둔다. 실행은 Linux와 Python 3.12, 미리보기는 FFmpeg와 FFprobe가 필요하다.

## 대화로 바꾸기

에이전트는 사용자의 요청을 아래 항목으로 변환하고 비공개 설정을 바꾼다. 사용자에게 JSON 편집을 맡기지 않는다. 설정 변경은 다음 배치부터 적용한다. 이미 시작한 배치에는 생성 시점의 설정과 해시가 남는다.

| 요청 예시 | 변경할 키와 기본값 |
|---|---|
| 같은 장소에서 15분까지 묶자 | group_gap_minutes 10 |
| 최근 이틀만 겹쳐서 보자 | overlap_hours 72 |
| 첫 실행은 일주일만 보자 | first_days 7 |
| 일요일에 일주일치 누락 확인 | recheck_weekday 7, recheck_days 7 |
| 사진도 후보에 넣자 | include_photos true |
| 화면 녹화도 보자 | exclude 배열에서 screen_recording 제거. 기본값은 screenshot, screen_recording, live_motion |
| 영상당 다섯 장을 보자 | frames_per_video 3, thumbnail_width 360 |
| 말소리 감지를 덜 엄격하게 하자 | vad_level 1, 범위 0~3, 클수록 엄격 |
| 정밀 검토는 상위 세 건까지 | review_limit 5, minimum_score 70, priority_score 85 |
| 형제 교감 비중을 높이자 | weights에서 interaction 등을 조정해 합계를 100으로 유지 |
| 오후 수집 목표를 바꾸자 | timezone Asia/Seoul, batch_times 13:30 및 20:30. 외부 예약에는 따로 적용해야 한다 |

저장소 기본값은 discovery.json이다. 작업별로 W/policy.json이 우선한다. 변경 예시로 비공개 patch.json에 아래처럼 변경분만 담는다.

~~~json
{"group_gap_minutes":15,"review_limit":3,"weights":{"interaction":25,"surprise":20}}
~~~

~~~sh
python -m pip install -r discovery-requirements.txt
python -B test_discovery.py
W=../private-discovery
python discovery.py "$W" show
python discovery.py "$W" update "$W/patch.json"
python discovery.py "$W" show
# 필요한 경우 update 결과의 previous 값을 사용한다.
python discovery.py "$W" restore "$PREVIOUS"
~~~

update는 규칙을 검증하고 이전 설정을 policies에 보관한 뒤 원자적으로 교체한다. 유효하지 않은 변경은 적용하지 않는다. 설정에 계정명, 인증정보, URL, 명령문을 넣지 않는다.

## 수집기와의 연결 규격

1. window로 조회 기간을 구한다. 시간에는 UTC 오프셋을 포함한다. 수집기는 해당 범위까지 페이지를 읽고, 누락 가능성이나 색인 경고가 있으면 complete를 false로 둔다. 최근 N개만 읽고 기간 전체를 확인했다고 표시하지 않는다.
2. 자산별로 안정적인 id, captured_at, kind를 담는다. 선택 항목은 added_at, revision, sha256, tags, favorite, audio다. 수정된 원본의 revision을 바꾼다. 정보가 없는 태그는 추정하지 않는다. 즐겨찾기는 참고용이다. 늦게 들어온 항목은 추가 시각이 있으면 포함하되 촬영 시각으로 묶는다.
3. plan은 설정과 함께 신규 항목을 batches 폴더에 저장한다. 이전 검토 건은 같은 사건의 context에만 둔다. 인접 시각 차이가 기준 이하일 때 묶고 다른 사건은 검토자가 나눈다. 파일 길이·밝기·움직임으로 탈락시키지 않는다.

~~~json
{
  "from":"2026-01-01T20:30:00+09:00",
  "until":"2026-01-08T20:30:00+09:00",
  "complete":false,
  "assets":[
    {"id":"v1","revision":"1","captured_at":"2026-01-08T17:00:00+09:00","kind":"video","audio":true},
    {"id":"p1","captured_at":"2026-01-08T17:04:00+09:00","kind":"photo","tags":[]}
  ]
}
~~~

~~~sh
python discovery.py "$W" window
python discovery.py "$W" plan "$W/manifest.json"
# B에는 plan이 출력한 batch 값을 사용한다.
python discovery.py "$W" preview "$B" "$W/paths.json"
python discovery.py "$W" rank "$B" "$W/reviews.json"
python discovery.py "$W" reviewed "$B" "$W/ids.json"
~~~

## 원본 검토와 순위

- paths.json은 이미 접근이 허용된 파일만 참조한다. 예시로 {"v1":"input/clip.mp4","p1":"input/still.jpg"}를 사용한다. 경로는 이 파일이 있는 폴더 하위로 한정한다. 미리보기는 batches/B/preview_key 폴더에 저장한다. 실패한 항목은 재시도 표시를 남긴다.
- 사진 한 장 또는 영상의 등간격 대표 프레임, 길이, 가로세로, 오디오 유무, SHA-256을 확인한다. 첫 오디오 트랙의 WebRTC VAD 발화 후보는 review.json의 voice_ms에 밀리초로 기록한다. 자동 전사가 아니다. 음성 후보가 비었거나 도구가 실패해도 대사 검토를 생략하지 않는다. 소리와 맥락을 확인한 다음 평가한다.
- reviews.json은 event 값을 키로 삼는다. 각 값의 예시는 아래와 같다. 사람이든 에이전트든 실제 검토를 마친 뒤에만 표시한다. 사생활 검토를 통과하지 않았거나 원음 확인이 필요하지만 끝내지 못한 사건은 보류한다. 제외 판정은 자동 게시 승인이 아니다.
- 점수는 반전, 교감, 공감, 도입, 공유, 편집 가능성 각 0~10점에 설정한 가중치를 적용해 100점으로 환산한다. rank는 해당 배치 기준을 유지한다. rerank는 같은 인자에 현재 평가 비중, 컷과 정밀 검토 상한만 반영한다. 기존 파일과 점수표는 보존한다. 선정 후 원본 확인과 세 가지 기획안은 기존 storyboard.py 절차를 따른다.
- ids.json은 실제 경량 검토를 마친 자산 ID 배열이다. 예를 들어 ["v1","p1"]을 쓴다. 계획과 미리보기만으로 완료 처리하지 않는다. 목록이 불완전해도 개별 검토 이력은 남긴다. 기간 전체와 대상 검토가 모두 확인돼야 through가 전진한다. gap이 true면 기간 밖 누락 여부를 별도로 확인한다. 범위를 자동으로 무제한 확장하지 않는다. 동일 내용 중복은 SHA-256이 양쪽에 있을 때 감지한다.

~~~json
{
  "privacy_safe":true,
  "audio_checked":true,
  "ratings":{"surprise":9,"interaction":9,"relatability":7,"hook":8,"share":8,"editability":8}
}
~~~

## iCloud 메타데이터 수집

icloud_batch.py는 기존 비공개 볼륨의 /data/icloud 세션과 .account를 사용한다. 본인 인증은 별도로 진행한다. 원본 파일 다운로드, Drive 전송, 외부 게시를 수행하지 않는다. 인증 요청이 발생하면 입력을 시도하지 않고 종료한다. 임시 세션과 원시 파일 경로는 작업 후 폐기한다. 실행 로그에 집계와 고정 오류 유형만 남긴다.

- Linux x86_64, Python 3.12, 쓰기 가능한 /data 볼륨이 필요하다. 시작 시 icloudpd 1.36.2의 배포 파일 해시를 검사한다. batch_command.py는 검토한 세 파일을 포함한 Railway 시작 명령을 생성한다. 공개 저장소의 최신 코드를 실행 시 자동 로드하지 않는다.
- /data/discovery/policy.json은 매번 다시 읽는다. 시간표는 Railway cron에서도 별도로 동기화한다. 이 파일을 바꿔도 cron 자체는 바뀌지 않는다.
- 촬영 시각 기준으로 최근 목록을 필터링한다. 기본 300개, 범위 시작에 도달하지 못하면 최대 1,200개까지 다시 조회한다. 상한 도달과 색인 경고는 누락 가능성으로 표시하고 완료 기준을 앞당기지 않는다. 첫 수집이 계속 불완전하면 첫 조회 범위를 다시 보면서 새 항목만 추가한다.
- /data/discovery/inventory.json의 pending은 검토 대기 목록이고 last_events는 최근 실행에서 새로 추가된 묶음의 ID다. 같은 입력을 저장 직후 다시 계산해 중복 추가가 없는지 확인한다. 실제 에이전트의 검토 완료 기록은 별도다.
- CLI의 name-id7이 포함된 경로와 촬영 시각을 볼륨 전용 키로 HMAC 처리한다. Apple 전체 자산 ID나 콘텐츠 해시는 아니다. 이름 변경, 짧은 ID 충돌, 기간보다 오래된 촬영분의 지연 업로드는 구분이 제한된다. 스크린샷은 전용 출력 분류, 화면 녹화는 일부 표준 파일명 패턴으로 구분한다. Live Photo 동영상은 수집하지 않는다.
- 테스트는 python -B test_icloud_batch.py 로 실행한다. 외부 연결 없이 가상 목록, 가상 세션과 프로세스로 검증한다.

## 수집 대기 목록에서 기획으로 넘기기

`intake.py`는 기존 수집기의 inventory.json과 접근이 승인된 로컬 원본을 연결한다. 인증, 원본 다운로드, 업로드, 게시를 실행하지 않는다. inventory.json 옆의 policy.json과 seen.json을 읽고 last_run 기준으로 선별한다. 경로표는 자산 ID와 경로표 하위의 상대 파일명을 연결한다. iCloud의 가명 ID만으로 파일을 추측하지 않는다.

```sh
W=../private-discovery
B="$W/batch-01"
J="$W/job-01"
python -B intake.py prepare "$W/inventory.json" "$W/paths.json" "$B"
# 에이전트가 실제 원본과 미리보기를 확인하고 reviews.json 사본에 기록한다.
python -B intake.py rank "$B" "$W/checked.json"
# EVENT는 selected 목록에서 선택한 사건 ID다.
python -B intake.py scan "$B" "$W/checked.json" "$W/paths.json" "$EVENT" "$J"
python -B workflow.py init "$J/run.json"
python -B workflow.py record "$J/run.json" scan scan.json
```

- 배치와 작업은 새 폴더에 저장한다. plan.json에는 원본 SHA-256, 메타데이터 해시, 대표 프레임 시각, 발화 후보, 당시 평가 기준이 남는다. 경로가 없거나 자료가 손상된 경우 해당 묶음을 보류하고 held_assets로 알린다. 실파일 해시가 같으면 한 건만 검토한다.
- reviews.json의 사건별 assets에서 preview가 가리키는 폴더의 프레임과 원본을 확인해 frames_checked, expression, action을 채운다. 관찰할 수 없는 표정은 보이지 않는다고 적는다. 음성이 있으면 원음을 직접 듣고 dialogue에 원본 초 단위 start, end와 speaker, text, status를 적는다. 확인된 checked 또는 confirmed만 사용한다. 대사가 필요 없으면 빈 배열과 skip_reason을 남긴다. 음성 감지 실패는 대사 부재로 해석하지 않는다.
- 묶음별 privacy_safe와 필요한 audio_checked 확인 후 여섯 가지 ratings를 평가한다. 관찰 내용과 점수는 검토자가 정한다. rank는 미확인 묶음을 보류하고 기준을 통과한 후보와 점수를 반환한다. scan은 다시 순위를 계산한 뒤 승인된 후보의 파일만 작업 폴더로 복사하고 해시를 재검증한다.
- 생성된 scan.json의 장면, 대사, 원본 해시와 연결 ID를 보존한다. 기획은 사본으로 시작한다. 수집 대기 목록과 검토 완료 이력은 바꾸지 않는다. 통합 테스트는 `python -B test_intake.py`로 실행한다.

## 과거 촬영분과 저성과 게시물 재검토

`archive.py`는 저장된 목록에서 기본 30일 이상 지난 촬영분만 새 비공개 대기 목록으로 분리한다. 촬영 시각은 보존한다. 새 대기 목록에서만 added_at에 수집 기준 시각을 넣어 오래된 원본도 기획 검토에 포함한다. 이전 추가 시각과 선택 이유는 archive.reasons에 남긴다. 원래 목록과 seen.json은 변경하지 않는다.

```sh
W=../private-discovery
python -B archive.py "$W/inventory.json" "$W/archive-01" --min-days 30 \
  --links "$W/projects.json" --metrics "$W/performance.json"
python -B intake.py prepare "$W/archive-01/inventory.json" "$W/paths.json" "$W/review-01"
```

- 과거 원본만 살피려면 성과 옵션을 생략한다. 미검토분이 기본이며, 검토 이력이 있는 원본을 명시적으로 다시 볼 때 `--revisit 자산ID`를 반복할 수 있다. 촬영일과 자료 종류 제한은 그대로 적용한다.
- projects.json의 형식은 `{"schema":1,"projects":{"프로젝트해시":{"assets":["원본ID"],"remade":false,"successful":false}},"excluded":[]}`이다. 키는 analytics.py의 project, 원본 ID는 해당 scan.json의 intake.assets에서 실제 사용한 자산 ID를 확인해 연결한다. 알려진 성공작, 재편집한 작품, 재사용 금지 원본은 꼭 기록한다. 파일명이 같다고 연결하지 않는다.
- performance.json은 analytics.py가 만든 성과 이력이다. 연결된 게시물별 최신 관측을 같은 플랫폼에서 경과 시간이 ±20% 이내인 다른 게시물과 비교한다. 차이는 최대 24시간이며 비교 대상 게시물마다 가장 가까운 관측치 하나를 쓴다. 비교 대상이 3건 이상이고 연결한 모든 게시본의 조회수 백분위가 25 이하일 때만 저성과 후보에 넣는다. 표본이 부족하거나 지표가 없는 연결 작품은 보류한다.
- 같은 원본이 성공작, 재편집작, 제외 목록에 있으면 재검토 요청이나 저성과 판단보다 우선해 제외한다. 다른 ID의 동일 내용은 양쪽에 SHA-256이 있어야 식별한다. 목록·검토 이력·프로젝트 연결 자료에 없는 사용 이력은 추측하지 않는다. 후보는 새 원본과 동일한 재생·사생활·음성 검토를 거친다. 자동 편집과 재게시는 수행하지 않는다.

## 행동 중심 가족 영상 선별

신규 가족 촬영분은 prepare에 --story를 붙여 [8항목 비교](.agents/skills/edit-reels/references/story.md)를 사용한다. 명시한 경우에만 기존 여섯 항목의 가중치를 대신한다. privacy_safe, frames_checked와 필요한 원음 검토를 먼저 확인한다. 발굴 당시의 선택·반응·직후 행동과 원본 초는 scan의 intake.story에 남고 각 시안이 참조하는 실제 장면과 대조한다. 같은 배치에 다른 척도를 섞지 않는다.
