# Reels Harness

**GPT가 영상을 보고 편집을 결정하면, 이 도구가 그 결정을 재현하고 수정 범위를 검증한다.**

1. 새 영상은 별도 작업 폴더에 두고 대사와 구도를 확인한 뒤 편집표를 작성한다.
2. 기준본의 체크포인트를 저장한다. 요청한 시간의 장면과 자막을 찾아 변경 계획을 검토한다.
3. 새 버전으로 출력한 뒤 나머지 장면과 소리가 보존됐는지 검사한다.

가족 영상, 원본 경로, 실제 자막, 편집 캐시는 저장소에 올리지 않는다. 예제와 테스트는 합성 영상으로 실행한다.

한국어 세로 영상 편집을 위한 Linux 명령줄 도구. 원본을 보존하고 별도 JSON으로 구간, 구도, 확대, 화자, 대사, 고정 모자이크, 음량을 지정한다. 장면별로 렌더링 결과를 재사용하며 30fps MP4와 대사 SRT, 검사 보고서를 생성한다. 자동 전사, 얼굴 추적, 상시 실행 서버는 포함하지 않는다.


## 디자인과 모션그래픽

새 편집표에만 [디자인과 자막 타이밍](.agents/skills/edit-reels/references/design.md)을 선택한다. 7종 프리셋, 구절별 강조와 등장 시각, 프레임별 대비 보정, 5종 평면 그래픽과 3종 입체 그래픽을 지원한다. 기존 프로젝트는 원래 편집표와 버전을 보존한다. 외부 렌더러 없이 기본 기능을 실행하며 선택적인 HTML 합성에만 HyperFrames가 필요하다.

참고 영상은 reference.py에서 로컬 통계와 편집자 관찰을 구분해 기록한다. refdb.py에서 비공개 색인을 만들고 스타일이나 편집 리듬을 비교한다. 게시본이 확인되면 [편집 시점과 성과](ANALYTICS.md)를 살핀다. 테스트는 test_visual.py, test_camera_metrics.py, test_reference.py, test_refdb.py, test_motion.py, test_bridge.py 등으로 실행한다.

## 프로젝트용 편집 스킬

[영상편집봇](.agents/skills/edit-reels/SKILL.md)이 작업별 지침을 선택한다. 설치한 코드와 지침이 같은 릴리스인지 `python -B skill_runtime.py check`로 검증한다. 기존 작업은 이전 커밋과 잠금 파일을 유지한다. 개인 프로필은 저장소 밖에서 관리한다.

- [32개 항목과 검증 방법](IMPLEMENTATION.md)
- [프로젝트 생성과 재개](WORKFLOW.md) · [중단 및 오류 복구](RECOVERY.md)
- [촬영분 발굴](DISCOVERY.md) · [자막과 화면 연출](DIRECTION.md)
- [품질 검사와 에이전트 역할](QUALITY.md)
- [편집 피드백과 취향](MEMORY.md) · [게시 성과와 실험](ANALYTICS.md)

인스타그램과 유튜브는 비공개로 내보낸 CSV·JSON을 사용한다. 영상 해석과 실제 재생 검토, 권한이 있는 에이전트 호출은 실행 환경에서 담당한다. 지표만으로 성과의 원인을 확정하지 않는다. 영상과 편집 자료의 공개 게시나 외부 공유는 수행하지 않는다.

## 인물과 행동 중심의 새 가족 영상

[기획 기준과 JSON 예시](.agents/skills/edit-reels/references/story.md)에 따라 새 가족 영상은 `intake.py prepare … --story` 또는 `storyboard.py scan … --story`로 시작한다. `storyboard.py compare brief.json`으로 A/B/C의 질문과 8항목 가중 점수를 비교한다. 선택한 장면의 동작 범위와 자막 없는 반응은 초안부터 검수까지 이어진다. 점수는 편집자가 입력한 가설이며 이전 프로젝트, 원본 대사, 사용자 선택을 바꾸지 않는다. `python -B test_story.py`로 합성 자료를 검증한다.

## 시작하기

Debian 13, Python 3.12, Git, FFmpeg 7.1(libx264, AAC 포함), ffprobe, fonts-noto-cjk에서 확인했다. Python 가상 환경에서 아래 명령으로 설치하고 합성 영상으로 검사한다.

```sh
python -m pip install -r discovery-requirements.txt
python test_render.py
```

작업 폴더는 저장소 밖에 둔다. 원본을 ../job/input.mp4에 두고 실행한다. 새 프로젝트는 입력 전체를 사용한다. 원본이 여러 개라면 start.py 뒤에 순서대로 추가한다.

```sh
python start.py ../job/v1.json ../job/input.mp4
python reel.py ../job/v1.json
python reel.py ../job/v1.json --width 540 -o ../job/preview.mp4
python reel.py ../job/v1.json -o ../job/final.mp4
```

## 버전 고정과 복원

Git 저장소 루트에서 실행한다. ZIP만 받은 경우 일반 편집은 위 명령으로 가능하며 버전 복원 실험에는 Git 저장소와 커밋이 필요하다. Git에 등록한 작업용 코드와 session.py는 검토한 버전을 사용한다. 실행 환경의 의존성은 별도로 준비한다.

```sh
set -eu
origin="$(pwd)"
pin="$(git rev-parse HEAD)"
engine="$(python session.py "$origin" ../job --pin "$pin")"
python "$engine/reel.py" ../job/v1.json
engine="$(python session.py "$origin" ../job)"
```

원격에서 복원하려면 origin에 `https://github.com/notadev-iamaura/ReelsHarness_agent.git`을 넣고 pin에 검토한 전체 커밋 SHA를 넣는다. 첫 실행은 지정 버전을 가져와 합성 영상 편집과 자막 변경 테스트를 통과한 뒤에만 작업 폴더에 engine.lock.json을 저장한다. 이후에는 같은 저장소와 잠금 파일을 사용한다. 캐시가 사라지면 같은 커밋을 다시 가져온다. 다른 버전으로 바꿀 때는 새 SHA를 --pin으로 지정한다. 이전 커밋도 같은 방식으로 복원할 수 있다. 원격 저장소에 커밋이 남아 있고 네트워크에서 접근할 수 있어야 한다. 오프라인 재현이 필요하면 검증한 코드 ZIP을 별도 보관한다.

커밋 고정은 코드를 보존한다. 폰트와 FFmpeg가 다른 환경에서 출력 바이트까지 같다는 보장은 없다. session.py가 새 대화에서 자동 실행되려면 별도 실행 환경의 작업 시작 절차에 연결해야 한다. 프로젝트별로 한 번에 한 작업을 실행한다.

## 편집표

- clips 배열의 start, end는 원본 초 단위다. 끝은 제외한다. camera는 시작과 끝의 [중심 x, 중심 y, 가로 폭]을 원본 픽셀로 지정한다.
- gain은 dB, mute는 음소거, voice_filter는 음성 정리 옵션이다. blur에는 고정 영역 [x, y, 폭, 높이]를 배열로 넣는다.
- 각 컷의 cues에 아래 형식의 자막을 넣는다. 시간은 해당 컷 시작 기준 초다. 제목은 title, 대사는 line, 강조는 focus, 상황은 note, 결말은 end를 쓴다. 이름표는 style.labels에서 정의한다.

```json
[{"id":"line1","style":"line","speaker":"A","text":"안녕하세요","start":0,"end":0.8,"locked":false}]
```

```sh
python reel.py ../job/v1.json --edit line1 '반가워요' -o ../job/v2.json
python reel.py ../job/v2.json -o ../job/revision.mp4
```

locked가 true인 문구에는 --confirmed가 필요하다. --clean은 자막과 이름표를 생략한다. 전체 영상은 컷 단위로 다시 합친다. 새 출력 파일명을 사용한다. .cache에는 영상과 음성이 포함된다. 프로젝트, 원본, 캐시, 보고서, 자막, 로그는 비공개로 보관한다.

## 대화형 에이전트에서 사용하는 체크포인트

명령은 에이전트가 실행한다. 렌더러가 원본을 분석하거나 얼굴을 자동 인식하지 않는다. 에이전트는 원본을 보고 편집표를 만든 뒤 기존 컷과 자막을 ID로 수정한다. 아래 예시는 line1 자막을 넣은 v1.json을 전제로 한다. 시점은 완성본 기준이다.

```sh
python agent.py snapshot ../job/v1.json --out ../job/base.json
python agent.py inspect ../job/base.json --at 0.4
python agent.py render ../job/base.json --out ../job/a.mp4
```

inspect 결과의 base를 아래 예시의 BASE_ID에 넣고 change.json을 작업 폴더에 만든다. 대사 시작과 끝은 해당 컷의 시작 기준 초다.

```json
{"base":"BASE_ID","changes":[{"clip":"cut01","cue":"line1","set":{"color":"#FFE889","size":88}}]}
```

```sh
python agent.py plan ../job/base.json --patch ../job/change.json
python agent.py apply ../job/base.json --patch ../job/change.json --out ../job/next.json
python agent.py render ../job/next.json --out ../job/b.mp4
python agent.py verify ../job/base.json --child ../job/next.json --before ../job/a.mp4 --after ../job/b.mp4
python pack.py pack ../job/next.json ../job/b.mp4 ../job/private.zip
python pack.py restore ../job/private.zip ../restored
```

- 자막 단위로 text, speaker, style, start, end, size, position(화면 높이 비율 0.12~0.79), color를 변경할 수 있다. 긴 글자는 화면 폭에 맞춰 작아진다. 잠긴 대사 내용과 화자 변경은 plan과 apply에 --confirmed가 필요하다.
- 컷 단위로는 cue 키를 생략하고 camera, anchor, blur, gain, mute를 변경한다. gain 또는 mute는 전체 오디오 믹스를 다시 처리할 수 있다. 컷 추가와 순서, 길이 변경은 편집표를 새로 구성하고 별도의 snapshot으로 시작한다.
- verify는 요청 대상 컷 밖의 디코딩 프레임과 오디오를 비교한다. 자막만 수정한 컷은 자막의 노출 시간과 글자 영역 밖도 압축 오차를 감안해 검사한다. 구도나 효과를 함께 바꾼 컷은 수동 대조가 필요하다. 렌더링 결과와 보고서, 프로젝트 버전이 서로 일치해야 한다.
- pack은 원본 파일과 원음 캐시를 제외하고 설정과 출력용 영상 조각을 보관한다. 이 묶음은 비공개다. 신뢰하는 본인 작업 파일만 복원한다. restore가 알려준 위치에 해시가 일치하는 원본을 놓은 뒤 project.json을 사용한다. 이전 버전으로 돌아가려면 그 시점의 JSON에서 새로 분기한다.

## 원본 확인부터 세 가지 시안까지

새 영상 작업의 기획 인터페이스는 `storyboard.py`다. 에이전트가 원본을 보고 대사와 장면을 해석한다. 도구가 파일, 시간, 자막 상태, 인용 일치 여부와 보드 구성을 검사한 뒤 원본 프레임을 추출한다. 합성 영상과 사진을 사용한 실행 예제는 test_render.py의 planning 함수에 있다.

```sh
python storyboard.py scan ../job/brief.json ../job/clip.mp4 ../job/photo.jpg
# 에이전트가 원본을 검토하고 brief.json의 scene, speech, dialogue를 채운다.
python storyboard.py check ../job/brief.json
# 에이전트가 검수한 대사를 기준으로 subject, recommend, options를 채운다.
python storyboard.py boards ../job/brief.json ../job/boards
# 선택을 받았거나 기획 결정을 위임받은 뒤 실행한다.
python storyboard.py choose ../job/boards/review.json B ../job/selected.json
python storyboard.py seed ../job/selected.json ../job/raw.json
```

- 원본은 기획 파일과 같은 폴더 또는 그 아래에 둔다. scan은 영상 길이, 크기, 오디오 유무, 사진 방향, 해시를 기록한다. scene에는 실제 장면을 적는다. 음성이 없는 소스는 none을 유지한다. 오디오가 있어도 대사 자막이 필요 없으면 skip과 reason을 적는다. 사용하려면 use를 지정한다.
- dialogue는 ID로 찾는 객체다. 한 항목에 source, start, end, speaker, text, status를 둔다. 시간은 원본 초 단위다. checked는 직접 확인한 문구, confirmed는 사용자가 확정한 문구, uncertain은 확인 필요, omit은 사용하지 않을 구간이다. 미확정 항목은 check에서 review로 반환한다. 미확정이나 생략한 대사는 보드에 인용할 수 없다.
- options는 id가 A, B, C인 세 항목이다. 각각 title, angle, ending, beats를 채우고 recommend에 한 ID를 적는다. 각 장면은 source, at(원본 초, 사진은 0), seconds(예상 편집 길이), label, action, quote(검수한 대사 ID) 또는 copy(편집 문구)를 쓴다. crop과 blur는 선택 사항이다. crop은 0~1 비율의 [x,y,폭,높이], blur는 해당 사각형의 배열이다. 최종 영상의 픽셀 좌표와 단위가 다르다.
- boards는 세 JPG와 3쪽 PDF, 비공개 review.json을 만든다. 화면 가림을 확인하고 해당 기획 파일을 결과와 함께 비공개로 보관한다. choose는 선택한 안의 문구·출처를 유지한다. seed는 선택한 장면별 편집 초안과 자막, 가림 영역을 생성하고 사진은 무음 MP4로 준비한다. 에이전트가 실제 구간과 연출을 다듬는다. 사진에서 파생한 무음 영상도 향후 동일한 원본 해시 복원을 위해 비공개로 유지한다.
- 이전 체크포인트의 부분 수정은 위의 inspect, plan, apply, verify를 사용한다. 이미 결정된 편집 방향은 변경하지 않는다.

## 가족 대화 영상

새 작업에 `style.profile`을 `family`로 지정하면 흰색 기울임 제목과 부드러운 그림자를 적용한다. 실제 발화가 바뀌거나 중간에 멈춘 지점은 검토한 대로 남긴다. 원음에서 확인한 노래 자막은 `lyric`에 가는 명조로, 상황 설명은 `aside`에 작게 표시한다. 제목과 상황 설명은 상단을 공유하므로 같은 순간에는 하나만 쓴다. 일반 대사에는 `line`을 쓴다.

기본 구도는 고정한다. 표정이 중요한 한 컷에서만 선택적으로 `reaction`을 지정하면 한 번 천천히 다가갔다가 출발 구도로 복귀한다. `target`은 원본의 중심 x, 중심 y, 가로 폭이다. `times`는 컷 시작 기준으로 확대 시작, 도착, 복귀 시작, 복귀 완료의 네 시점이다. 각 방향에 최소 1.2초를 확보한다. 아래는 5초짜리 컷의 일부 설정이다.

```json
{"camera":[[540,960,1080],[540,960,1080]],"reaction":{"target":[500,820,760],"times":[0.2,2,2.8,4.8]}}
```

확대는 컷 단위 패치로 추가하거나 null로 해제할 수 있다. 여러 컷에서 확대하거나 급격히 왕복하는 설정은 이 프로필의 검사에서 걸러진다. 대체 문자와 분리된 한글 자모도 검사한다. 웃음·울음 표기는 보존하고, 그 밖의 의도적 자모 표현은 확인한 자막에 한해 `intentional_text`를 전체 원문과 일치시킨다.

## 역할별 기본 모델

| 역할 | 이름 | 모델 | 추론 강도 |
|---|---|---|---|
| 총괄 | orchestrator | GPT-6.3 Astra | xhigh |
| 소재 발굴 | scout | GPT-6.3 Astra | high |
| 편집·제작 | editor | GPT-6.3 Astra | xhigh |
| 홍보 문안 | growth | GPT-6.3 Astra | high |
| 품질 검수 | reviewer | GPT-6.3 Astra | high |
| 성과 분석 | analyst | GPT-6.3 Astra | high |
| 단순 파일 정리 | file_manager | GPT-6.2 Sol | medium |

프로젝트 설정을 지원하고 신뢰하는 환경에서는 .codex/config.toml과 .codex/agents/의 설정을 사용한다. 별도 실행 환경에서는 검토한 저장소 루트에서 Python 3.12로 기본값을 읽고 호출할 때 적용한다.

```sh
python -B agent_models.py
python -B agent_models.py editor
```

이 명령은 설정을 JSON으로 출력한다. 모델 호출이나 현재 대화의 모델 변경은 수행하지 않는다. 역할 설정은 렌더링 엔진과 분리되어 있어 이전 체크포인트를 복원할 때도 현재 역할 설정을 사용할 수 있다.

## 신규 촬영분 선별

[소재 발굴 절차와 설정](DISCOVERY.md)에서 기간, 시간 묶음, 제외 유형, 대표 프레임, 음성 감지, 평가 비중과 정밀 검토 수를 조정한다. 별도 수집기가 제공하는 비공개 목록으로 작업한다. 편집 엔진과 독립적으로 실행하며 기존 영상의 체크포인트를 변경하지 않는다.
