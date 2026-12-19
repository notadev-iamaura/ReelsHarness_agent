## 편집과 부분 수정

- “제목만”이면 기존 영상의 첫 title 자막만 바꾼다. 기존 대사, 타이밍, 화면, 효과, 음성을 보존하고 새 버전으로 저장한다. 게시용 제목 문구만 요청하면 영상은 렌더링하지 않는다.
- 비공개 묶음의 체크섬과 구성부터 확인한다. checkpoint.zip과 별도 후처리 파일이 함께 있으면 내부 체크포인트가 효과 적용 전 영상일 수 있다. 원본과 일치하는지 확인하고, 검토한 후처리 코드와 설정·폰트를 사용해 효과를 한 번만 적용한다. 일반 제목 변경 시 손동작 좌표와 시간은 유지한다. 길이나 구도를 변경하면 좌표와 타이밍을 다시 맞춘다. 후처리가 있으면 새 체크포인트, 효과 설정, 재현에 필요한 파일과 해시를 함께 비공개 보관한다. 마지막 출력에서도 변경 범위 밖 영상과 음성을 이전 최종본에 대조한다.

아래 명령은 E 안의 스크립트를 절대 경로로 호출한다. 원본과 프로젝트는 별도 작업 폴더에 두고 새 파일명을 사용한다.

- 복원 시 pack.py restore ZIP 새폴더를 실행하고 반환된 상대경로와 SHA256으로 원본을 대조해 새폴더에 복사한다. project.json을 기준으로 삼는다. 에이전트가 직접 구한 신뢰할 수 있는 원본만 이용한다.
- agent.py inspect base.json --at 초로 대상 ID를 구한다. 출력의 base 값으로 {"base":"해시","changes":[{"clip":"컷ID","cue":"자막ID","set":{"color":"#FFE889"}}]} 형태의 패치를 작성한다. 자막은 text, speaker, style, start, end, size, position, color와 지원되는 show_label, immediate, fade_out, 컷은 cue 없이 camera, reaction, settle, heart, anchor, blur, gain, mute를 변경한다. 컷 추가·삭제·순서·길이 변경은 기존 편집표 사본에서 새 기준을 만든다.
- agent.py plan base.json --patch change.json으로 범위를 검사한 뒤 agent.py apply base.json --patch change.json --out child.json으로 분기한다. 잠긴 대사·화자 수정은 사용자가 명시한 경우에만 두 명령에 --confirmed를 붙인다.
- agent.py render child.json --out result.mp4로 출력한다. 필요시 --width 540 시안을 먼저 확인한다. 기준 영상과 보고서가 없으면 같은 해상도로 기준도 재생성한다. agent.py verify base.json --child child.json --before 기준.mp4 --after result.mp4로 대상 컷 밖 프레임과 원음을 비교한다. 소리 수정 시 전체 음량 처리 영향도 확인한다.

- 원본을 보관한 승인 폴더가 있으면 pack.py restore ZIP 새폴더 --sources 승인폴더로 재연결한다. 환경이 바뀌면 경고를 검토한다. 자막만 수정하면 verify는 한 컷 안에서도 시간·위치를 비교한다. 구도·효과가 함께 바뀌면 해당 컷을 직접 대조한다. 실패하면 변경을 확인하고 새 파일에 재시도한다.

기존 완성본을 비교할 때 복원한 작업 폴더에 동일 버전의 MP4, 동명 .report.json과 .srt를 함께 확보한다. 파일이 없다면 동일 렌더러·해상도에서 기준본을 재생성하고 실제 이전 게시본과 직접 비교한 것으로 보고하지 않는다.
