# 발화 시각과 피사체 위치에 맞춘 편집

검수한 초안에 적용하고 그 결과를 확인한 다음 체크포인트를 만든다. 실행 전에 초안과 주석을 코드 저장소 밖의 비공개 작업 폴더에 둔다. 아래 명령은 작업 폴더에서 실행한다. E는 엔진의 절대 경로다.

```sh
python -B "$E/direction.py" edit.json --template notes.json
# 검수자가 원본에서 확인한 시각과 위치를 notes.json에 기록한다.
python -B "$E/direction.py" edit.json notes.json --out directed.json
python -B "$E/agent.py" snapshot directed.json --out base.json
```

주석 양식의 project 해시와 source는 보존한다. 승인한 기획에서 연결된 발화 구간은 양식에 미리 들어간다. 나머지는 원음과 화면을 확인한 사람이나 에이전트가 기록한다. 프로그램은 표정이나 대사를 직접 인식하지 않는다.

아래는 1~5초 구간의 한 컷에 대한 clips.cut01 예시다.

```json
{
  "source": "src01",
  "speech": {"line": [2.25, 2.9]},
  "subject": "conversation",
  "emotion": "laughter",
  "mode": "auto",
  "at": 3.0,
  "samples": [
    {"at": 2, "boxes": [["face", 0.48, 0.21, 0.10, 0.21], ["gaze", 0.65, 0.29, 0.06, 0.05]]},
    {"at": 3.7, "boxes": [["hand", 0.35, 0.58, 0.07, 0.14]]}
  ]
}
```

- 모든 시간은 원본 초 단위다. speech는 자막 ID별 발화 시작과 끝을 지정한다. 예시의 line은 컷 기준 1.25~1.9초로 정렬된다. 대사와 화자는 그대로 둔다. 발화가 컷을 벗어나거나 자막끼리 겹치면 시간을 재검토한다.
- boxes는 종류, 왼쪽, 위쪽, 폭, 높이 순이다. 좌표는 원본 크기 대비 0~1 비율로 쓴다. face는 얼굴, hand는 손, gaze는 시선이 향하는 여백이나 대상, object는 사물이다. 시작·중간·끝과 동작의 양 극단을 포함한다. 표시한 모든 위치가 들어오게 구도를 맞춘다. samples가 비어 있으면 기존 구도를 유지한다.
- subject는 conversation, gesture, demonstration 중 하나다. emotion은 neutral, surprise, laughter, tender 중 선택한다. at은 강조할 원본 시각이며 생략하면 배열의 가운데 샘플을 쓴다.
- auto는 보통 고정 구도를 유지한다. 놀라거나 웃는 반응에는 접근 후 복귀를, 가족 일기 마지막 컷의 다정한 반응이나 손짓에는 접근 후 정지를 우선한다. 시연 중에는 반응 확대를 피한다. 필요한 시간이 부족하면 고정 구도로 둔다.
- 명시적인 mode는 static, reaction, settle 중 선택한다. 지정한 동작을 우선하고 한 작품에 최대 한 번 움직인다. 기존 이동이나 하트가 있는 컷의 구도 변경은 좌표를 다시 검토할 때까지 중단한다.

새 출력의 원음, 얼굴과 손의 전체 움직임, 가림 영역, 자막과의 겹침은 시안으로 확인한다. 주석이 없는 시점의 피사체 위치는 별도로 검수한다.
