# 검수와 저장

1. QUALITY.md의 검수 양식과 인수인계 규격을 사용한다. 실제로 원본과 결과물을 재생해 확인한다. 장면 누락, 확정 대사와 화자, 자막 가독성, 음향, 개인정보, 움직이는 인물 가림, 첫 화면과 결말을 확인한다. 확인 범위를 과장하지 않는다.
2. quality.py template 기준.json 결과.mp4 --out review.json을 실행하고 검토자가 확인한 점수와 시간대별 근거를 채운다. quality.py check 기준.json 결과.mp4 --review review.json --out qa.json을 실행한다. 독립 검수자가 실제로 참여했을 때만 --independent를 추가한다. 미확인은 승인할 수 없다. 실패한 단계에서 분기하고 다시 검사한다.
3. 통과한 뒤 pack.py pack 기준.json 결과.mp4 새이름_private.zip으로 비공개 묶음을 만든다. 원본과 사진에서 생성한 무음 소스는 ZIP에 없으므로 별도 보존한다. 작업 이력과 추가 후처리 파일도 비공개 보관한다. 최종 영상과 복원 자료를 구분해 전달한다.

실패 시 RECOVERY.md에 따라 recovery.py status W/run.json으로 진단하고 마지막 정상 단계까지 branch로 분기한다. render가 다음 단계일 때 recovery.py render W/run.json --out result.mp4를 실행하면 기술 검사 후 render 단계도 등록된다. 이 경우 render를 중복 등록하지 않는다. 검수 실패를 임의로 통과시키지 않는다.

planning.story가 있으면 [행동과 관계](story.md)의 watch 구간과 추가 검수 항목을 최종본에서 대조한다. 기획 배점과 재생 검수 결과를 따로 관리한다.

시각 연출이 적용되면 [디자인과 모션](design.md)의 네 항목도 검수한다. visual_review의 시각은 자동 검출한 물체나 인물이 아닌 레이아웃 충돌 후보와 대비 주의 구간이므로 재생 근거를 남긴다.
