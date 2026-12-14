# Gemvis 일정 화면과 고정 창

- 홈 대시보드 상단에서 오늘과 앞으로 7일(오늘 포함)의 미완료 할 일과 Google 일정을 봅니다. 지난 미완료 할 일은 별도로 표시하며 날짜를 변경하지 않습니다.
- GitHub는 지정한 저장소의 나에게 할당된 열린 이슈와 내가 작성한 열린 PR(초안 포함)을 보여줍니다. 리뷰 판정·머지 기록·GitHub Projects 동기화는 이 버전에 포함되지 않습니다.
- 외부 연동 없이도 기존 Gemvis 할 일이 표시됩니다. 두 서비스는 각각 별개로 실패를 표시합니다.

## Windows 고정 창

1. Windows 설정 스크립트로 의존성과 화면을 준비합니다. Python 설치에 Tk/Tcl이 포함되어야 합니다.
2. 프로젝트의 로컬 `.env`에 `GEMVIS_AGENDA_WIDGET=1`을 추가하고 기존 방식으로 실행하면 고정 창이 같이 열립니다.
3. 서버가 이미 실행 중이면 프로젝트에서 `.\venv\Scripts\python.exe scripts/agenda_widget.py --port 8000`으로 창만 열 수 있습니다. 포트를 바꿨다면 같은 값을 전달합니다.
4. 창의 **항상 위**를 해제하거나 닫아도 브라우저의 Gemvis는 계속 동작합니다.

## 선택: GitHub 연결

1. Gemvis의 **설정 → GitHub 연결**에서 저장소 이름을 `owner/repository` 형식으로 입력합니다.
2. 해당 저장소의 이슈와 PR을 읽을 수 있는 GitHub 토큰을 입력하고 **저장소 연결**을 누릅니다. 저장소마다 별도로 등록할 수 있습니다.
3. 같은 화면에서 저장한 토큰을 교체하거나 삭제합니다. 변경 사항은 서버 재시작 없이 적용됩니다.

토큰은 로컬 사용자 폴더의 `~/.gemvis/github-agenda.json`에 저장되며 설정 조회에는 저장소 이름과 설정 출처만 표시됩니다. 기존 `.env`의 `GEMVIS_GITHUB_REPOS`와 `GEMVIS_GITHUB_TOKEN`도 계속 사용할 수 있습니다. 같은 저장소를 화면에서 등록하면 화면에서 저장한 토큰을 우선 사용하고, 이 토큰을 삭제하면 기존 `.env` 설정을 다시 사용합니다.

## 선택: Google 캘린더 연결

1. 본인이 쓰는 Google Cloud 프로젝트에서 Calendar API를 사용 설정하고 **Desktop app** OAuth 클라이언트 JSON을 받습니다. 테스트 앱이면 본인 계정을 테스트 사용자로 추가합니다.
2. 최신 의존성 설치 후 `.\venv\Scripts\python.exe scripts/connect_google_agenda.py "C:\path\to\client.json"`을 실행합니다.
3. 브라우저에서 일정을 읽는 권한만 승인합니다. 기본 캘린더 대신 다른 캘린더를 읽으려면 로컬 `.env`에 `GEMVIS_GOOGLE_CALENDAR_ID`를 지정합니다.
4. 이 연동을 끄려면 Google 계정에서 액세스 권한을 해제하고 로컬 `~/.gemvis/google-agenda.json`을 삭제합니다. 직접 환경 변수로 연결한 경우 해당 변수도 제거합니다.

일정 API는 localhost에서만 열어 두고 프록시로 외부 공개하지 마세요. 외부 요청은 연동을 설정한 경우에만 발생합니다. 저장한 토큰은 API 응답에 포함되지 않으며, 외부 서비스에서 읽어 온 제목과 링크는 로컬 캐시에 저장하지 않습니다.
