# 피드백

MEMORY.md에서 형식을 확인한다. 검수한 변경만 feedback.py add 비공개.sqlite 기준.json 수정.json --reason 실제이유 --project 작업ID로 기록한다. 개별 작품 한정은 once가 기본이다. 지속적인 선호임이 확인된 경우만 --scope preference를 사용한다. 개인 대사·이유·수정 전후 정보는 공개 저장소, 외부 서비스로 전송하지 않는다. 철회한 요청은 feedback.py cancel 비공개.sqlite 기록ID로 제외한다.

- candidates로 서로 다른 작업에 반복된 선호와 충돌을 확인한다. 문구·화자·개별 사연은 새 영상에 자동으로 옮기지 않는다. 지속 반영에 동의한 항목만 approve로 새 설정 파일에 반영한다.
- 검수 완료한 작품은 remember로 근거와 장면 태그를 기록할 수 있다. 게시 관측값이 확인된 경우만 --analytics로 연결한다. 새 작업에서 search로 관련 사례를 찾고 이번 원본의 맥락을 우선한다.
