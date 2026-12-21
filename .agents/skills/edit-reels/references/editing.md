# 신규 편집

작업 폴더의 user-preferences.json 또는 사용자가 마련해 둔 비공개 프로필에서 labels, tags, instructions와 서식을 읽는다. 원본과 최신 요청, 해당 프로젝트의 확정값이 우선이다. 기존 체크포인트는 이 단계에서 변경하지 않는다.

신규 초안은 preferences.py family --settings 비공개설정 --project raw.json --out edit.json으로 준비한다. 별도 설정이 없으면 --settings를 생략한다. 체험단에는 commercial을 사용하고 월령이나 가족 태그를 넣지 않는다. 필수 표기와 정확한 방문·제품 정보를 확인한다. 방향이 미리 확정되면 start.py raw.json 원본들로 시작할 수 있다.

## 가족 영상

- 제목은 촬영 당시 월령, 인물·관계, 궁금한 행동을 두 줄에 담는다. 날짜가 불명확하면 월령을 추측하지 않는다. 지정 문구와 문장부호가 우선이다. 첫 프레임에 실제 장면과 title을 겹치고 immediate=true로 시작한다. 기본 9:16, 1080×1920, 30fps이며 보통 첫 3초 내에 제목을 거둔다. 20~50초는 참고 범위다.
- 질문과 대답, 말실수, 발음, 웅얼거림, 고쳐 말하기, 반응의 순서를 살린다. 한 호흡씩 흰색 명조로 표시하고 확인된 모든 대사에 speaker와 show_label=true를 유지한다. 대사는 locked로 보호한다. 화자가 불명확하면 확인 전 이름을 추정하지 않는다. 해설은 note 또는 aside로 구분하고 실제 노랫말은 lyric으로 구분한다. 소리를 만들어 채우지 않는다.
- 시간은 컷에서 원본 초, cues에서 컷 상대 초다. camera는 원본 중심 x, y, 가로폭으로 시작과 끝을 지정한다. 기본은 고정이고 필요한 경우 한 컷에만 reaction으로 접근·유지·복귀하거나 마지막 컷의 settle로 접근·정지한다. 각 이동은 1.2초 이상, 마지막 정지는 0.5초 이상 둔다. 손·표정이 결말이면 자막을 먼저 걷고 동작을 끝까지 살린다. 실제 얼굴·행동을 바꾸지 않는다.
- 밤 홈캠은 원본과 비교해 tone=night, night_mark와 quiet_room, voice_filter를 선택한다. room_fade는 마지막 말 뒤에만 적용한다. 원음 보존 지시를 우선한다.
- 원본 해시, 선택한 장면, 대사·화자, 실제 가림 상태를 확인한다. agent.py snapshot edit.json --out base.json으로 기준을 만들고 agent.py render base.json --out result.mp4를 실행한다. 필요하면 별도 이름과 --width 540으로 먼저 확인한다.

## 구도와 발화 기준 자동 조정

필요한 경우 DIRECTION.md를 참고해 direction.py edit.json --template notes.json으로 주석 양식을 만든다. 원음을 듣고 원본 기준 발화 구간, 실제 프레임의 얼굴·손·시선과 장면 감정을 기록한다. direction.py edit.json notes.json --out directed.json으로 편집표를 생성하고 구도와 배치를 직접 확인한 뒤 snapshot에 사용한다. 사용자가 고정한 구도와 시간을 우선한다.

선택안의 planning.story와 원본 keep 구간을 보존한다. 지정 편집은 다시 기획하지 않고 사용자가 원한 동작이 빠지지 않았는지 확인한다. 결말이 손짓이면 직전의 망설임과 직후 상대의 반응도 확인하고 동작 전용 컷에는 자막을 덮지 않는다.
