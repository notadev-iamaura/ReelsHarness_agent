# 소재 발굴

신규 촬영분을 요청하면 DISCOVERY.md에서 정책과 검토 기준을 확인한다. 수집기는 메타데이터만 제공한다. 사용자가 승인한 위치의 원본으로만 미리보기와 검토를 진행한다. intake.py prepare INVENTORY.json PATHS.json BATCH로 묶음을 만들고, reviews.json을 복사한 뒤 실제 프레임과 소리를 보며 작성한다. 음성 감지는 전사 결과가 아니다. 표정과 행동의 맥락은 직접 확인하고 확인하지 못한 정보는 비워 두고 보류한다.

intake.py rank BATCH REVIEWED.json으로 검토 완료한 후보의 순위를 구한다. 선택된 후보를 intake.py scan BATCH REVIEWED.json PATHS.json EVENT JOB으로 넘긴다. JOB/scan.json과 검증된 미디어로 기획을 시작한다. 목록 조회와 실제 검토 완료를 구분하고 자동 게시하지 않는다.

과거 촬영분이나 재편집 후보를 요청하면 archive.py INVENTORY.json 새폴더로 기존 목록과 분리한다. 게시물 비교에는 --links projects.json --metrics performance.json을 함께 쓴다. 기준과 제외 이유를 확인하고 현장음·표정·행동을 다시 검토한 뒤 intake로 넘긴다.

새 가족 촬영분은 [행동과 관계](story.md)에 따라 prepare에 --story를 추가한다. 과거 6항목 배치와 정보 중심 콘텐츠에는 기존 기준을 유지한다.
