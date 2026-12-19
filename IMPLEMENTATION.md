# 개선 항목과 검증 방법

테스트는 합성 영상과 생성된 입력을 사용한다. 성공한 테스트는 구현의 동작을 확인하며 실제 조회수, 비용 절감이나 영상의 감정 전달 효과는 별도 자료로 평가한다.

## P0 · 결과물 보존

| 항목 | 구현 | 확인할 테스트 |
|---|---|---|
| ENG-01 | 자막·무자막 영상의 캐시 키를 분리한다. | test_cache |
| ENG-02 | 자막 수정 전후의 시간과 글자 영역을 비교하고 범위 밖 변화와 무변경을 거부한다. 구도·효과 수정은 컷 단위로 확인한다. | test_scope |
| HAR-01 | 선택한 장면과 컷·자막을 ID로 연결한다. 같은 원본의 여러 구간을 유지한다. | test_continuity |
| QLT-01 | 확정 대사·화자·원음·필수 가림 조건이 누락되면 실패한다. 움직이는 대상은 재생 검수도 필요하다. | test_continuity, test_quality |

## P1 · 프로젝트와 스킬

| 항목 | 구현 | 확인할 테스트 |
|---|---|---|
| ENG-03 | 실행 도구와 폰트의 해시, 패키지 버전·설치 기록을 저장한다. | test_restore |
| ENG-04 | 원본 폴더에서 해시가 일치하는 파일을 다시 연결하고 캐시 없이 재출력한다. | test_restore |
| HAR-02 | 신규·위임·직접·수정 모드별로 순서를 검사한다. | test_workflow |
| HAR-03 | 단계별 파일과 해시, 장면·편집본 ID를 공통 작업 기록에 연결한다. | test_workflow |
| HAR-04 | 완료 파일 변경을 식별하고 마지막 정상 단계에서 재개한다. | test_workflow |
| SKL-01 | 단일 진입점에서 작업별 지침을 분리한다. | test_skill |
| SKL-02 | 비공개 취향을 새 가족·협찬 프로젝트에 구분 적용한다. | test_preferences |
| SKL-03 | AGENTS.md는 실행 원칙을, 작업별 지침은 편집 규칙을, 역할 파일은 모델 설정을 관리한다. | test_skill, test_preferences |
| AGT-01 | 역할별 인수인계의 실행자·입출력·해시와 완료 증빙을 검사한다. | test_quality |
| QLT-02 | 기술 검사와 실제 재생 평가를 구분하고 필수 항목은 점수와 별개로 검사한다. | test_quality |

## P2 · 자동화와 연출

| 항목 | 구현 | 확인할 테스트 |
|---|---|---|
| ENG-05 | 변경한 컷과 음향 설정에 따라 재사용하며 손상된 오디오 캐시를 재구성한다. | test_cache |
| HAR-05 | 일시적 오류만 한 번 재시도한다. 파일 손상은 이전 단계에서 분기한다. | test_recovery |
| SKL-04 | 작업 유형에 따라 필요한 참고 문서만 읽는다. | test_skill |
| SKL-05 | 버전과 파일 해시를 비교하고 이전 작업은 원래 커밋으로 복원한다. | test_skill, session.py |
| AGT-02 | 작업 종류·위험과 위임 범위로 역할을 선택한다. 호스트가 실제 호출한다. | test_dispatch |
| AGT-03 | 편집자와 검수자의 실행 ID, 인수인계, 동일한 영상 버전을 확인한다. | test_dispatch |
| QLT-03 | 원본에서 확인한 발화 시각을 컷 기준 자막 시간으로 변환한다. | test_direction |
| QLT-04 | 검토한 얼굴·손·시선 위치에 맞춰 프레임을 계산한다. | test_direction |
| QLT-05 | 장면과 감정에 맞춰 고정·왕복 확대·마지막 확대를 선택한다. | test_direction |
| DSC-01 | 촬영 목록과 승인된 로컬 경로를 검토한 뒤 기획 초안을 생성한다. | test_intake |
| DSC-02 | 대표 프레임·음성 감지·검토한 표정·행동·대사와 점수를 연결한다. | test_discovery, test_intake |
| MEM-01 | 실제 수정 내역과 이유, 적용 범위를 취소 가능한 비공개 기록으로 남긴다. | test_feedback |

## P3 · 운영 이력 활용

| 항목 | 구현 | 확인할 테스트 |
|---|---|---|
| AGT-04 | 허용된 모델 중 실측 성공률·품질이 유지되고 평균 비용이 낮은 조합을 선택한다. | test_dispatch |
| DSC-03 | 과거 미검토 자료와 비교 가능한 저성과 게시본을 별도 목록으로 만든다. | test_archive |
| MEM-02 | 반복된 크기·위치·색 선호의 근거와 충돌을 확인하고 승인한 설정만 새로 내보낸다. | test_feedback |
| MEM-03 | 검수된 완성본의 구도·전개·자막 근거를 검색하고 측정 성과와 구분한다. | test_feedback |
| ANA-01 | 릴스·쇼츠 CSV 또는 JSON을 게시물 ID와 결과물 해시로 연결한다. | test_analytics |
| ANA-02 | 플랫폼과 관측 기간이 유사한 게시물을 비교해 한 가지 실험을 제안한다. | test_analytics |

## 릴리스 검사

Python 3.12, FFmpeg, Noto CJK, discovery-requirements.txt의 의존성이 필요하다. 작업 폴더 밖에서 저장소 루트를 열고 아래 명령을 실행한다. 코드나 지침을 수정한 개발자는 변경 범위를 먼저 검토한 뒤에만 `python -B skill_runtime.py build`로 호환성 목록을 갱신한다. 사용 중에 불일치를 없애려고 재생성하면 안 된다.

```sh
set -eu
python -B skill_runtime.py check
for suite in test_*.py; do python -B "$suite"; done
```
