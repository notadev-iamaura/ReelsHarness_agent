# 디자인 선택과 실제 렌더

새 영상은 첫 편집표를 만들 때 아래에서 주된 목적 하나를 골라 style.design에 넣는다. 캐릭터의 감정은 표정·발화와 사용자 설명이 뒷받침할 때만 자막별 emotion으로 표시한다. 명시한 색과 글꼴이 우선이다. 기존 작업의 재개와 부분 수정에는 새 기본값을 소급하지 않는다.

| 소재 | design | 연출 |
|---|---|---|
| 일상 대화 | natural | 흰 명조와 작은 이름표, 손짓 직전 자막 종료 |
| 말장난 | comedy | 바뀐 음절 또는 낱말 하나를 소리에 맞춰 강조 |
| 따뜻한 장면 | emotional | 얇은 명조, 반응을 읽을 시간 확보 |
| 어두운 실내 | homecam | 차분한 명조와 파스텔, 원본이 더 선명하면 야간 보정 생략 |
| 방문·체험 | experience | 장소와 핵심 경험, 짧은 안내 |
| 여행 | travel | 장소·경과와 장면 전환 |
| 설명 | information | 고딕, 비교하는 두 대상의 위치 고정 |

배경·본문·강조의 6/3/1은 시각적 비중을 뜻한다. 화면을 인위적으로 재색칠하지 않는다. 대조는 글자와 위치도 다르게, 감성 장면은 유사색으로 묶는다. 서체는 한 편에 2~3개 이내. 제목, 대사, 짧은 손메모를 구분한다. font는 sans, serif, light, hand를 지원한다. 로컬 REELS_FONT_DIR의 FamilyHand.ttf는 이용 권한과 한글 글리프가 확인된 경우에만 사용한다. 없으면 고딕으로 대체되므로 결과를 확인한다.

자막 원문은 그대로 두고 메타데이터만 추가한다. 아래는 확정 문구 중 ‘구름’이 자막 시작 0.42초 뒤에 실제로 들리는 경우의 예시다.

```json
{"emotion":"curious","spans":[{"text":"구름","at":0.42,"motion":"pop","scale":1.15}]}
```

- emotion은 neutral, playful, surprise, warm, calm, curious, urgent 중 선택한다. 생략 시 neutral이다. 대사의 화자명과 기본 강조색은 등록된 화자색을 따른다.
- at은 컷 시작이 아닌 자막 시작 기준 초다. 같은 낱말이 반복되면 occurrence를 1부터 센다. reveal은 발화에 맞춰 표시, pop은 5프레임 안팎 확대 후 복귀, fade는 4프레임 안팎의 등장이다. scale은 1~1.3, 색상은 #RRGGBB로 제한한다. 들리기 전 답을 감춰야 하면 답을 포함한 말꼬리까지 함께 지연한다. SRT에는 원문과 자막 전체 시각이 유지된다.
- 자막이 있는 영상은 report.json의 shots[].design에서 자막별 min_before, min_after, low_contrast, worst_at(컷 기준 초), fallback을 확인한다. 불투명한 글자 중심 픽셀의 밝기 대비 하위 10%를 기준으로 필요한 부분만 자동 보정한다. 압축 전 4.5가 목표다. 미달·표본 누락·글꼴 대체는 실제 완성본에서 확인한다. 영상 시작, 발화 직전과 직후, 가장 낮은 대비 시점과 엔딩을 검수한다.

## 참고 영상과 모션

참고 파일이 주어졌으면 비공개 작업 폴더에서 다음을 실행한다. 웹 주소만 있고 파일 접근이 없으면 직접 확인한 화면의 관찰 범위를 적고 자동 측정치로 채우지 않는다.

```sh
python -B "$E/reference.py" sample.mp4 --out breakdown --fps 12 --events observed.json
```

관찰 파일이 없으면 --events를 생략한다. 예시는 [{"kind":"hook","start":0,"type":"question"},{"kind":"caption","start":0.4,"end":1.3,"type":"pop"}]이다. 후킹, 자막, 반전, 반응은 직접 관찰한 항목만 넣고 제목과 대사는 기록하지 않는다. reference.json과 VIDEO.md에서 추정 컷·대표색·화면 변화·확대 배율·무음을 확인한다. 플래시, 가림, 움직이는 피사체, 정지 화면은 오차를 낼 수 있다. 원본에 맞는 기법 한 가지와 관찰할 지점을 고르고, 다른 영상의 사건이나 그래픽을 옮기지 않는다.

컷별 graphics 배열은 컷 안에서만 유효하다. start/end는 초, 색은 color로 지정하며 위치는 화면 비율이다. 가족 일상은 기본적으로 비워 둔다. 협찬 영상에서는 제일 중요한 정보 하나를 보여준다.

```json
[{"kind":"card","x":0.47,"y":0.28,"start":0.2,"end":1.8,"text":"산책로 입구","detail":"호수 방향"}]
```

- arrow는 x,y에서 x2,y2까지, circle은 중심 x,y와 짧은 변 기준 반지름 r이다. bars는 중심 x,y와 실제 근거가 있는 labels 2개, values 2개를 사용한다. route는 points에 위치 쌍을 2~12개 넣는다.
- 동시 3개 이하. 얼굴·손·이름과 겹치지 않게 한다. 결과의 visual_review 시각과 주변을 확인하고 graphic_clearance, word_timing, color_contrast, visual_hierarchy를 실제로 검수한 뒤에만 승인한다. 가림은 자동 추정하지 않는다. 부분 수정에서는 해당 컷에 graphics 배열 전체를 전달한다.
- 추가적인 HTML 타이틀이 필요한 경우에만 준비된 로컬 HyperFrames와 Chromium을 쓴다. 0.10.76에서 검증했다. 필요하면 HYPERFRAMES_BROWSER_PATH를 실행 파일로 지정한다. 일반 렌더는 이 도구에 의존하지 않는다.
```sh
python -B "$E/hf_bridge.py" master.mp4 --label "산책로" --at 1 --seconds 1.5 --out extra --cli /absolute/path/to/hyperframes
```
별도 산출물 extra/composite.mp4는 재인코딩한 후처리본이다. 검수된 기준본과 분리해서 receipt.json, HTML, layer.mov를 함께 보관하고 실제 영상에서 시작·종료·가림·폰트·오디오를 다시 확인한다. 수정할 때 기준본에서 효과를 한 번만 적용한다. 후처리본에 기준본 보고서를 재사용하지 않는다.

## 비공개 레퍼런스 색인

허용된 비공개 작업 폴더에서만 관리한다. 다른 폴더의 DB를 자동으로 가져오지 않는다. 첫 등록 전 한 번만 init을 실행한다.

```sh
python -B "$E/refdb.py" init references.sqlite
python -B "$E/refdb.py" add references.sqlite breakdown/reference.json --type travel --tags visual
python -B "$E/refdb.py" search references.sqlite --type travel --min-seconds 5 --limit 5
python -B "$E/refdb.py" recommend references.sqlite draft/reference.json --type travel --limit 3
```

태그는 reference.py의 분류값으로 제한한다. 원본, 대사, 원본 경로는 저장하지 않는다. DB에는 원본 식별 해시가 있으므로 비공개로 취급한다. 비교할 시안도 같은 표본율로 분석한다. distance가 작을수록 측정한 편집 특성이 가깝다. delta는 참고본 수치에서 시안 수치를 뺀 값이다. 길이와 박자가 비슷해도 실제 반응과 대사가 우선이다.

## 여행과 설명 영상의 입체 연출

graphics에 pin3d, object3d, route3d를 선택할 수 있다. object3d의 shape는 cube 또는 octahedron이다. size는 짧은 변의 0.16~0.70이다. 아래 경로는 3차원 평면 위의 개략도다. 위경도나 실제 지도에 해당하지 않는다. camera의 yaw, pitch는 도 단위, distance는 장면 단위이며 시작과 종료 값을 준다.

```json
{"kind":"route3d","start":0.2,"end":2.8,"x":0.47,"y":0.42,"size":0.5,"points":[[0.1,0.7],[0.45,0.15],[0.9,0.6]],"camera":{"yaw":[-25,35],"pitch":[50,35],"distance":[5,4]}}
```

별도로 일반·여행 컷에서 camera_path는 [컷 안의 초, 원본 중심 x, 원본 중심 y, 잘라낼 폭] 배열을 2~24개 받는다. 시작·끝 좌표는 camera와 일치해야 한다. 장면 앞뒤를 정지하고 중간만 부드럽게 이동할 수 있다. 예시는 3초짜리 1080×1920 원본에 [[0.3,540,960,1080],[1.5,560,920,880],[2.6,540,960,1080]]이다. family 프로필과 reaction, settle에는 함께 쓰지 않는다. 촬영된 표정과 손, 가림 범위를 먼저 확인한다.
