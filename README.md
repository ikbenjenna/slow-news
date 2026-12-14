# The Slow News v0.1

## 설치 (GitHub)
1. 공개 `slow-news` 저장소 생성. ZIP의 내용 전체를 저장소 루트에 넣는다. 숨김 폴더 `.github/workflows/daily.yml`도 반드시 포함한다. GitHub 웹 업로드에서 숨김 폴더가 누락되면 해당 경로의 파일을 Create new file로 직접 생성한다.
2. Settings > Secrets and variables > Actions > New repository secret: `GEMINI_API_KEY`.
3. Settings > Pages > Source: GitHub Actions.
4. Actions > Daily Slow News > Run workflow. 성공 시 Pages URL에서 `/latest.json` 및 `/index.html` 확인.
5. 기본 모델은 `gemini-3.5-flash-lite`. 해당 계정에서 지원 여부와 무료 한도를 확인한다. 필요하면 Settings > Secrets and variables > Actions > Variables에 `GEMINI_MODEL`을 설정한다. 무료 이용을 보장하지 않는다. 결제 연결 없이 우선 검증한다.

## 운영
매일 06:25 KST 예약 실행, 06:30 발행 목표 (GitHub 예약 실행 지연 가능). 전날 KST 발행일이 명확한 기사만 사용한다. RSS 제목과 설명만 AI에 전달하며 원문 전체는 수집하지 않는다. 근거 부족, API 실패, 응답 검증 실패 시 새 배포를 중단해 기존 Pages를 유지한다. 출처는 AI가 아닌 수집 데이터에서 연결한다. 날짜는 뉴스 기준일 다음 날을 발행일로 지정하고 실제 생성 시각도 제공한다. 공개 데이터에 개인정보나 키를 넣지 않는다.

## 로컬 테스트
`python -m pip install -r requirements.txt`
`python -m unittest discover -s tests`
`python slow_news.py --collect-only` (API 키 없이 RSS 접속 테스트)
`python slow_news.py` (환경변수 GEMINI_API_KEY 설정 필요)

## 한계
- RSS 15개는 초기 후보이며 실시간 연결/기사 파싱/이용 조건 검증 전이다. 국토교통부·서울시는 직접 XML 주소가 확정되지 않아 Google News 사이트 검색 피드로 대체했으며, 링크가 Google News 중계 링크일 수 있다.
- 정확한 출처 ID와 길이 검증은 수행하지만 AI 요약의 사실성을 보장하지 않는다. 기사 전체가 아닌 RSS 설명을 근거로 한다. 발행 전 실제 기사와 대조하고 공개 배포 관련 이용 조건을 확인한다.
- 제목 유사도 제거는 동일 사건을 완벽히 통합하지 못한다. 후보는 분야별 균형과 최신성으로 뽑으며 AI가 최종 중요도를 평가한다.
- HTML은 승인한 v3 디자인을 바탕으로 작성했다. 실제 글꼴에 따른 넘침을 검증하지 않았으며 크레마 APK는 포함하지 않는다. 뉴스 길이 제한은 화면 적합성을 보장하지 않는다.
- 실제 API 호출, GitHub 배포, 크레마 HTTPS/물리 버튼은 아직 검증되지 않았다. GitHub Actions 태그는 편의상 주요 버전으로 고정했으며 운영 전 전체 커밋 SHA 고정을 권장한다.
