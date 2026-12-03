# 자격증 탐색기: 자격 정보와 시험일정

현재 등록된 자격을 검색하고 공식 출처의 시험일정을 확인하는 웹앱입니다. 로컬에서 `python web/server.py`를 실행해 <http://127.0.0.1:8765/>에서 사용할 수 있습니다. 배포 패키지 생성과 운영 절차는 [RELEASE.md](RELEASE.md)에 있습니다. 2026-11-24에 공식 공개 CSV 14종과 시행계획 PDF를 내려받았습니다. 원본은 `raw/`, 각 파일의 내려받은 시각, 해시, 행 수, 출처는 `manifest.json` 및 `document_manifest.json`, 검색용 정리본은 `catalog.sqlite3`에 있습니다.

## 처음 보는 분을 위한 안내

이 저장소에는 수집 코드, 웹앱 코드, 출처 검증 기록이 있습니다. 큰 검색 DB와 원본 파일은 Git에 넣지 않았으므로 실행하려면 [Releases](https://github.com/nnooww/qualifications-explorer/releases)의 ZIP을 받으세요. ZIP 안에는 실행에 필요한 DB와 웹앱이 함께 있습니다. GitHub에 코드를 올리는 것만으로 사이트가 열리지는 않으며, 이 앱은 Python 서버에서 실행합니다.

브라우저는 같은 서버의 `/api/stats`, `/api/qualifications`, `/api/qualifications/{id}`를 호출합니다. Python 서버는 SQLite에서 자격과 저장된 시험 일정을 읽고, **Q-Net 코드가 연결된 자격**을 검색하거나 열 때 [공공데이터포털 Q-Net 통합 시험일정 API](https://www.data.go.kr/data/15074408/openapi.do)를 서버에서 조회합니다. API 인증키는 `DATA_GO_KR_SERVICE_KEY` 환경변수에만 둡니다. 등록 민간자격과 다른 시행기관 일정은 PQI 등록 목록, 공식 CSV 및 기관 공고를 미리 수집한 자료입니다. 이 자료를 실시간 일정이라고 표시하지 않습니다.

배포 ZIP 실행 방법은 [RELEASE.md](RELEASE.md)에 적었습니다. Python 3.13 이상과 공공데이터포털 인증키가 필요합니다. 발표용으로 확인한 검색 순서는 [PRESENTATION.md](PRESENTATION.md)에 있습니다.

## 현재 확보한 범위

| 구분 | 공식 원본 | 원본 규모 | 정리 방식 |
| --- | --- | ---: | --- |
| 등록 민간자격 초기 원본 | [한국직업능력연구원 등록정보](https://www.data.go.kr/data/15075600/fileData.do) | 87,478행 | 2026-06-30 기준 등록완료 65,051건, 등록폐지 22,414건, 등록취소 13건. 상세 정보의 초기 원본. |
| 현재 등록 민간자격 | [민간자격정보서비스 검색](https://www.pqi.or.kr/inf/qul/infQulList.do) | 유효 등록번호 68,518건 | 2026-12-01 공식 검색 목록 14페이지에는 68,519행이 표시됐지만, 등록번호가 `미부여`인 1행을 근거와 함께 제외. 11월 28일과 비교해 새 유효 등록번호 및 목록 제외 0건. 앞선 동기화에서 새 등록 3,849건을 추가하고 현재 목록에서 빠진 382건은 검색에서 제외. |
| 국가전문자격 | [한국직업능력연구원 자격정보](https://www.data.go.kr/data/15090299/fileData.do) | 212행 | 자격명, 등급, 법률, 소관부처, 시행기관. 시험일정은 없음. |
| 국가기술자격 설명 | [기술사](https://www.data.go.kr/data/3073407/fileData.do), [기능장](https://www.data.go.kr/data/3073408/fileData.do), [기사](https://www.data.go.kr/data/3073409/fileData.do), [산업기사](https://www.data.go.kr/data/3073410/fileData.do), [기능사](https://www.data.go.kr/data/3073411/fileData.do), [전문사무](https://www.data.go.kr/data/3073412/fileData.do) | 3,708행 | `종목명, 항목, 내용`을 478종목으로 묶음. `취득방법`은 477종목에 있음. |
| 보건의료 국가시험 일정 | [한국보건의료인국가시험원 일정](https://www.data.go.kr/data/15061941/fileData.do) | 862행 | 1999~2026년의 시험, 접수, 합격예정 날짜. 2026년 표기 16행. |
| 데이터 자격검정 일정 | [한국데이터산업진흥원 일정](https://www.data.go.kr/data/15062838/fileData.do) | 947행 | 2006~2026년의 필기, 실기 구분 및 날짜. 2026년 시험일 22행. |
| Q-Net 국가자격 목록, 2026 일정 | [종목 목록 API](https://www.data.go.kr/data/15003024/openapi.do), [종목별 시험정보 API](https://www.data.go.kr/data/15003029/openapi.do) | 목록 613건, 일정 원본 1,691건 | 기술자격 513, 전문자격 100코드. 일정 원본을 필기/실기, 면접 단계별 2,980건으로 정리. 정상 응답이지만 일정 0건인 코드는 22개. |
| 2026년 현행 국가기술자격 | [국가기술자격법 시행규칙 별표 2](https://www.law.go.kr/DRF/flDownload.do?flSeq=145049913) | 541종목 | Q-Net 종목과 472건 정확 일치, 19건 표기 차이 확인. 현행 목록에 없는 Q-Net 과거 종목 22건 제외, 다른 시행기관 종목 50건 보강. 원본 PDF와 대조 JSON을 보관. |
| 2026년 국가기술자격 시행기관 | [고용노동부 검정시행계획](https://www.moel.go.kr/info/lawinfo/instruction/view.do?bbs_seq=20251200287) | PDF 2개 | 기관별 시행 종목표와 현행 법령 목록을 대조해 540종목의 시행기관을 연결. 별도 1종목은 2027년 공식 공고 각주로 확인. |
| 국가기술자격 2027 계획 | [고용노동부 공고](https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752) | PDF 2개, 일정 1,899건 | 전체 계획과 요약본을 `raw/`에 보관. 종목별 시행 회차와 등급별 날짜표를 대조해 현행 자격 466종목의 2027년 정기검정 기간을 연결. 2027년 시험 명칭이 달라진 5종목도 공고와 대조해 연결. |
| Q-Net 외 국가기술 2027 계획 | [고용노동부 공고](https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752) | 38종목, 일정 126건 | 8개 시행기관의 종목별 계획을 PDF 원문 쪽수와 대조해 연결. |
| 국가전문 2027 일정 | [국시원](https://www.kuksiwon.or.kr/cnt/c_1/view.do?seq=7), [한국원자력안전기술원](https://license.kins.re.kr/lice/LiceAction?act=KLIAC110R), [Q-Net 사회복지사](https://www.q-net.or.kr/man004.do?ARTL_SEQ=5279324&BOARD_ID=Q001&gId=52&gSite=L&id=man00402), [Q-Net 정수시설](https://www.q-net.or.kr/crf002.do?gId=54&gSite=L&id=crf00201), [Q-Net 변리사](https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282728&BOARD_ID=Q001&gId=51&gSite=L&id=man00402) 등 | 2027년 개별 공고 | 원자력 면허 7종 13단계, 사회복지사 1급 1월 16일, 정수시설 1, 2급 2월 20일 이후 3회, 변리사 1, 2차를 공식 자료와 대조. 정수시설 3급의 기존 1차 합격자 전용 특별시험은 신규 응시 일정으로 노출하지 않음. |
| 공공 능력시험 | [한국사능력검정시험](https://www.historyexam.go.kr/pst/view.do?bbs=noti&pst_sno=1000030163), [TOPIK](https://www.niied.go.kr/web/main/nid/niied_board/5912), [PSAT](https://www.mpm.go.kr/mpm/comm/noti/mpmNotice/index.jsp?boardId=bbs_0000000000000205&category=&cntId=1135&mode=view&pageIdx=1) | 3시험, 2027년 일정 22건 | 기관이 주관하는 능력평가를 국가자격과 구분해 검색. TOPIK은 국내 시험일만, PSAT은 응시연령 18세 이상을 표시. 한국사 제85회 정기 접수 날짜는 원문 요일과 맞지 않아 구조화된 날짜를 보류. |
| 민간 2027~2028 일정 | [KPC](https://license.kpc.or.kr/nasec/rceptexmncnfirm/selectExprschdul.do?year=2027), [KBS](https://www.kbskorean.org/articles/notice/detail/550), [한국세무사회](https://license.kacta.or.kr/web/info/info_diary_2027.aspx), [삼일회계법인](https://www.samilexam.com/notice/945), [AT](https://at.kicpa.or.kr/home/main_2027.jsp), [한국커피협회 바리스타](https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=1220), [대한민국한자검정시험](https://www.cjshanja.com/test_sch.php), [AFPK](https://ifpk.org/?data_usn=192666&mnu_usn=67&mode=view&page_no=1) 등 | 2027~2028년 현재 등록 60종목, 일정 464건 | 등록번호와 자격명, 시행기관을 검증해 연결. 삼일 공개 JSON에는 없는 2027년 공고 이미지의 28개 기록도 포함. 바리스타 일정 6건은 2028년 시험일. |
| 추가 확인한 2026~2027 시험 | [대한상공회의소](https://license.korcham.net/customer/noticeview.do?num=267646&pg=1), [국시원](https://www.kuksiwon.or.kr/notice/brd/m_51/view.do?etc1=21&itm_seq_1=1&seq=3977), [동물보건사](https://www.mafra.go.kr/home/index.do), [대한검정회](https://www.hanja.ne.kr/apply/info01.asp), [ICQA](https://www.icqa.or.kr/cn/board/notice/646), [AICE](https://aice.study/certi/examSchedule), [CTCE](https://www.ctce.or.kr/examguide/board.html?bcode=1&bidx=261&boardMode=view), [CPPG](https://cpptest.or.kr/new/board/noticeView.php?b_idx=195) 등 | 국가자격 28건, 민간자격 111건 | 공식 공고의 단계와 응시 조건을 확인해 139건 추가. 기관별 접수와 시험일은 변경될 수 있으므로 출처를 함께 저장. |

보조 원본으로 [국가자격 주무부처](https://www.data.go.kr/data/15112802/fileData.do), [CBT 과목 목록](https://www.data.go.kr/data/15069621/fileData.do), [NCS 능력단위별 자격종목](https://www.data.go.kr/data/15157045/fileData.do)(10,064행), [국가기술자격 공통 편성기준](https://www.data.go.kr/data/15137956/fileData.do)(630행)도 저장했습니다. CBT 과목 CSV는 `과목명` 목록으로, 개별 자격과의 연결 코드가 없어 그 자체만으로 종목별 공부 과목을 확정할 수 없습니다. NCS의 종목코드는 Q-Net 4자리 종목코드와 다른 체계이므로 그대로 합치지 않습니다.

## 2026-11-25~28 추가 수집

[한국평생교육인증원 새 사이트](https://www.npkoles.kr/sub5_4.asp)와 [기존 사이트](https://www.koles.kr/sub5_4.asp)의 과정별 시험기간 표를 현행 PQI 등록번호와 사이트 주소로 대조해 133종목의 일정 1,319건을 저장했습니다. 2026-11-25에 진행 중이거나 앞으로 열리는 수강반 기간만 포함하며, 해당 수강반만 응시할 수 있습니다. 원문에 등급별 구분이 없는 기간은 등급을 추정하지 않았습니다. 등록번호가 확인되지 않은 과정 1개는 제외했습니다.

[해양경찰청 수상구조사](https://imsm.kcg.go.kr/CLMS/main/emg/ExamScheYearList.do), [대한의학회 의사 전문의](https://exam.kams.or.kr/bbs/?code=notice_a&mode=view&number=159), [산림치유지도사](https://license.fowi.or.kr/index.do), [해기사](https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do), [목재교육전문가](https://winz.forest.go.kr/usr/edu/tem/selectTmbrEdctnNticMtterDtl.do?twbbsId=1351)의 공식 발표 날짜 126건을 추가했습니다. 취소된 회차, 발표되지 않은 정확한 날짜, 다른 전문의 직역의 날짜는 포함하지 않았습니다. [한국애견연맹](https://www.thekkf.or.kr/new_home/05_license/test_apply.php?t=1), [대한병원코디네이터협회](https://www.khca.or.kr/community/notice.asp?idx=6125&mode=view), [관리소ERP협회](https://kaeia.or.kr/bbs/board.php?bo_table=news&wr_id=481)의 민간자격 공고 58건도 등록번호 대조 후 추가했습니다. 한국애견연맹의 기관 소속자 전용 회차와 접수 상태는 시험 제목에 표시합니다.

[한국자격검정평가진흥원 FAQ](https://www.korea-edu.net/home/customer/faq.php) 등 10개 민간자격 관리기관의 공식 안내에는 수강자별 온라인 시험 또는 과제 제출 방식이 적혀 있습니다. 이 기관에 등록된 자격은 합계 2,932개지만, 기관의 공통 안내가 각 개별 자격의 현재 개설과 예외 운영까지 증명하지는 않습니다. 검색 화면에는 공통 시험일이 없는 이유와 공식 확인 링크를 표시합니다. 기관별 근거와 한계는 `audit_edupool_exam_mode_20261125.json`, `audit_large_private_issuer_modes_b_20261125.json`, `audit_top5_private_issuers_20261125.json`, `audit_large_private_issuer_modes_c_20261125.json`에 있습니다.

[한국교통안전공단 철도 면허·관제](https://lic.kotsa.or.kr/railroad/)의 2026년 시험기간 3건도 위 국가자격 126건에 포함했습니다. 공단 포털이 자동 수집을 막아 기관이 작성한 변경 HWP를 출판사 보관본에서 확인했으며, 날짜는 개인별로 다를 수 있습니다. 원본 해시와 출처 경위는 `audit_ts_rail_windows_2026.json`에 남겼습니다.

[해양경찰청 조종면허](https://boat.kcg.go.kr/home/custCnter/ntcInfo/infoView1.do), [한국소방안전원 소방안전관리자](https://www.kfsi.or.kr/), [기업재해경감협회 방재전문인력](https://www.bcdm.or.kr/) 및 마리나선박정비사의 공식 공고에서 국가자격 일정 138건을 추가했습니다. 전문약사, 환경교육사, 수의사, 환경측정분석사는 별도 공식 출처에서 12건을 추가했습니다. 응시 조건과 지역별 시행 여부는 각 일정 제목과 감사 파일에 기록했고, 개인별 예약일은 추정하지 않았습니다. `audit_national_first55_20261125.json`, `audit_national_second_half_sources_20261125.json`을 참조하세요.

[토파스 항공발권](https://www.topasweb.com/user/subj/SubjSeqUserList.do?searchEduCategoryCd=DAAA03), [한국바리스타교육협회](http://www.kobea.co.kr/bbs/board.php?bo_table=notice&wr_id=57), [한국브레인셈교육연구회](https://brainsem.co.kr/brain/board.php?board=licenceonly&command=body&config=5&no=6)의 민간자격 공고에서 등록번호를 대조해 20건을 추가했습니다. 기관별 또는 지역별 회차에는 응시 대상과 실제 예약일을 확인해야 합니다. 2025년 연간 취득자 1,000명 초과인 민간자격 151개를 조사 우선순위로 잡았고, 2026-11-27 현재 52개에 미래 일정이 저장됐습니다. 나머지 99개는 `audit_private_high_annual_recheck_20261125.json`에 확인 범위와 사유를 구분했습니다.

[한국문화센터연합회 2026년 4분기 공고](http://hanc.co.kr/service/bbs/board.php?bo_table=c_notice&wr_id=63)의 분야별 포스터와 현행 발급기관, 자격명이 정확히 맞는 공예 30종의 12월 5일 또는 12일 시험을 연결했습니다. 12월 19일 공고에는 대상 분야가 없어 종목별 날짜로 넣지 않았고, 포스터에 없는 등급과 시험시간도 추정하지 않았습니다(`audit_hanc_q4_2026.json`). [한국능률협회 기후공시전문가 과정](https://www.kma.or.kr/usrs/eduRegMgnt/eduRegInfoDetailForm.do?CRSSEQ_ID=129415&mkey=36333&p_crsseq_id=129415&p_ctgry_id=565&p_hmpgcd=30)의 2일차 자격시험은 2026년 12월 11일로 확인해 수강자 대상 일정으로 연결했습니다(`audit_kma_climate_disclosure_2026.json`). [명지대학교 부동산자산관리플래너 공고](https://gsre.mju.ac.kr/gsre/12540/subview.do)에는 2027년 1월 16일 필기시험과 2026년 11월 16일부터 30일까지의 접수가 명시되어 해당 자격에만 연결했습니다. 합격점수는 공고 안에서 값이 달라 저장하지 않았습니다.

민간자격 고취득 우선순위 151종을 다시 감사해 [토파스 항공예약 온라인 시험](https://www.topasweb.com/), [국제태권도사범자격](https://wta.kukkiwon.or.kr/kr/notice/detail?topMenuid=91&menuid=92&id=1567&page=1), [대한병원코디네이터협회](https://www.khca.or.kr/community/notice.asp?idx=6125&mode=view) 등에서 추가 일정을 확인했습니다. 이미 지난 회차와 동일 시험의 중복 입력은 제거했습니다. `audit_private_high_annual_recheck_20261125.json`은 정확한 종목별 날짜, 과정별 수시시험, 접근 제한을 구분합니다. 한 해 취득자 수를 누적 취득자 수로 바꾸어 검색 제외 여부를 판단하지 않습니다.

PQI 상세의 `검정시행일정`을 6개 대형 발급기관군의 현행 등록 **1,142종**에 대해 등록번호와 함께 전수 대조했습니다. 일정 날짜 텍스트는 **0건**, 기관 사이트 링크만 있는 항목은 **164건**, 일정란이 비어 있는 항목은 **978건**이었습니다. 링크를 날짜로 세거나 이 자격들이 시험을 시행하지 않는다고 단정하지 않습니다. 원본 1,142건의 해시와 결과는 `audit_private_six_issuers_20261125.json`, `raw/private_six_pqi_details_20261125.zip`에 보관했습니다. 다른 7개 발급기관의 755개 등록번호에는 공식 과정, 기관 목록, 접근 제한을 구분한 자격별 메모를 `private_seven_display_notes_20261125.json`에 남겼습니다. 과정 수강기간이나 대학 공통 시험일을 다른 개별 자격의 시험일로 입력하지 않았습니다.

[KBS미디어 평생교육원 AI비즈니스전문가](https://www.kbselife.com/alliance_korea/), [한국검정평가원 노인돌봄생활지원사](https://www.kied.kr/lecture/senior-care/senior-care.asp), [한국교육검정원 사물인터넷지도사](https://www.kefe.co.kr/sub/c_license/licenseD_10.asp), [한국능률협회 자격 교육](https://www.kma.or.kr/usrs/eduRegMgnt/eduRegMgntForm.do?mkey=36299&p_ctgry_id=527) 등은 공식 과정별 시험 또는 교육 안내를 확인했습니다. 해당 기관 주소가 등록된 자격의 검색 화면에는 확인 경로와 공통 시험일을 단정할 수 없는 이유를 연결했습니다. 한 과정에서 확인한 평가 방식이 그 기관의 다른 모든 자격에 적용된다는 뜻은 아닙니다. 원본과 해시는 `audit_large_private_guides_20261125.json`에 있습니다. NFT인증평가사와 같은 등록번호를 공식 응시 사이트가 `데이터(NFT)인증평가사`로 표기한 것도 확인해 이 이름으로 검색할 수 있게 했습니다(`audit_kdca_nft_exam_mode_20261125.json`).

(사)한국능력교육개발원 [커피바리스타 1급](https://www.caea.or.kr/pc/i_html/sub3_menu_3.php?part_idx=42)과 [2급](https://www.caea.or.kr/pc/i_html/sub3_menu_3.php?part_idx=52)의 2026년 말 및 2027년 필기, 지역별 실기 공고를 현행 PQI 등록번호 2008-0125에 대조해 **71건**을 저장했습니다. 자격은 1종이고 일정이 71건입니다. 공식 표의 접수기간 날짜·요일이 맞지 않는 4개 행은 접수일을 구조화하지 않고 시험일만 저장했습니다(`audit_caea_coffee_2026_2027.json`). 같은 5개 발급기관의 현행 자격 474종 PQI 상세를 대조했을 때 이 종목 1개만 일정 사이트 링크가 있었고, 나머지 473개 일정란은 비어 있었습니다(`audit_private_next_pqi_20261125.json`).

추가 10개 발급기관의 현행 등록 793종도 PQI 상세의 신원을 전수 대조했습니다. 날짜 텍스트는 0건, 날짜 없는 사이트 링크 69건, 일정란 공란 724건입니다(`audit_private_batch_b_20261125.json`, `audit_private_batch_c_20261125.json`). [마이에듀 공식 자격 목록](https://m.baeoomup.co.kr/license/license01.asp)에 등록번호가 정확히 나오는 42종은 과정 수료 후 별도 시험 없이 발급을 신청하는 방식으로 확인했습니다. 이 방식을 마이에듀의 다른 34종에 적용하지 않았습니다. 옛 사이트가 DNS 오류, 404 또는 다른 용도로 바뀐 경우에는 현행 시험 출처로 연결하지 않았습니다.

2026-11-27에는 [한국심리교육협회 새 사이트](https://npkopei.kr/sub5_4_2026.asp)와 기존 사이트의 시험기간표를 등록번호가 정확히 일치하는 37종에만 연결했습니다. 수강반별 진행 중 또는 향후 시험기간 **371건**을 저장했고, 4주·5주·6주 과정과 반 번호를 제목에 표시합니다. 같은 이름이라도 두 사이트의 등록번호가 다르면 분리했습니다(`audit_private_batch_d_kopei_20261127.json`). (사)가온누리는 2026년 매주 금요일 검정 안내를 게시하지만 개별 종목·등급에 적용되는지 확인되지 않아 날짜를 넣지 않았습니다. 한국교육문화협회 45종의 자격별 공고도 모두 확인했으나 2017년 공고여서 현재 날짜로 입력하지 않았습니다(`audit_private_batch_d_keca_links_20261127.json`). 추가 5개 발급기관 349종의 PQI 상세 감사는 `audit_private_batch_d_20261125.json`에 있습니다.

[동국대학교 제53회 자격검정 공고](https://edulife.dongguk.edu/ngrade/site/article/24/detail/115403)에 2027년 1월 5일 시험 대상으로 명시된 명상심리지도사와 풍수인테리어지도사 2종만 연결했습니다. 협의회 공통 일정의 전체 응시 종목은 공개되지 않아 다른 65종에는 적용하지 않았습니다. 추가 5개 발급기관 330종의 PQI 상세 중 256건은 일정란 공란, 70건은 기관 링크만, 4건은 과거 2026년 요강입니다(`audit_private_batch_e_20261127.json`).

11월 27일 공식 공고 재조회에서 [커피바리스타 2급 지역별 실기표](https://www.ekcba.or.kr/pc/html/sub2_menu_1_1.php)에 추가된 6회차를 별도 원본으로 저장했습니다. 토파스 항공예약의 이전 11월 29일 16:30 회차는 현재 공식 목록에서 보이지 않아 활성 일정에서 제외하고, 새로 공개된 15:30 회차를 추가했습니다. 이전 회차가 제외된 사유는 공개되지 않아 취소로 단정하지 않습니다(`audit_key_schedule_recheck_20261127.json`, `audit_topas_reservation_recheck_20261127.json`, `audit_caea_coffee_new_sites_20261127.json`).

11월 28일에는 [Q-Net 국가전문자격 2027년 사전공고](https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282729&BOARD_ID=Q001&gSite=L&id=man00402)의 35종목군을 현행 자격 78개에 대조해 **시험 단계 156건**을 추가했습니다. 이미 더 구체적인 개별 공고가 있는 12건은 중복 입력하지 않았습니다. 사전공고는 최종 시행계획에서 바뀔 수 있어 화면에 그 상태를 표시합니다(`audit_qnet_professional_preplan_2027.json`). 같은 공고에 2027년 격년 미시행으로 명시된 소방안전교육사와 호텔경영사는 자격을 유지하고 이유와 공식 링크를 표시합니다(`audit_qnet_professional_nonexam_2027.json`). [Q-Net 국가기술 2027년 제3회 필답형 실기 공고](https://www.q-net.or.kr/man004.do?ARTL_SEQ=5283125&BOARD_ID=Q001&gSite=Q&id=man00402)에서는 현행 120종의 종목별 날짜와 시각을 추가했습니다. 기존 실기 전체 기간과 별개인 구성요소임을 명시합니다(`audit_qnet_technical_written_practical_2027.json`).

2025년 한 해 취득자가 1,000명 초과인 민간자격 가운데 미래 일정이 없는 99종의 공식 확인 경로 56곳을 다시 조회했습니다. 새로 확정된 시험일은 없었으며, 다른 모집·파일 갱신 날짜를 시험일로 오인하지 않았습니다. 등록번호가 정확히 맞는 85종에 공식 확인 경로와 확인 범위를 연결했습니다(`audit_private_high_annual_sources_20261128.json`, `audit_private_high_annual_source_notes_20261128.json`).

[고용노동부 2027년 검정시행계획](https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752)으로 다음 시험일이 비어 있는 국가기술자격 19종의 사유를 대조했습니다. 이 가운데 7종은 2027년 정기시험을 쉬고 2028년 시행 예정, 2종은 2027년 폐지 예정, 8종은 지역별 상시검정 또는 별도 일정, 1종은 격년제에 따른 2027년 미시행, 1종은 2027년 검정형 미시행입니다. 정확한 시험일이 발표되지 않은 종목에는 날짜 대신 이 사유와 공식 링크를 표시합니다. 근거는 `audit_national_technical_missing_20261125.json`에 있습니다. 저장된 다음 일정이 없던 Q-Net 연결 94종도 2026-11-25 공식 일정 API로 다시 확인했지만 조회 범위에서 미래 시험일이 반환되지 않았습니다(`audit_qnet_missing_live_20261125.json`).

[농림축산식품부 발표](https://mafra.go.kr/home/5109/subview.do?enc=Zm5jdDF8QEB8JTJGYmJzJTJGaG9tZSUyRjc5MiUyRjU3ODA0MyUyRmFydGNsVmlldy5kbyUzRg%3D%3D)에 따르면 반려동물행동지도사 1·2급의 누적 합격자는 634명입니다. 2026년 최종 합격자 발표는 12월 말 예정이므로, 2026-11-25 현재 공식 확인된 누적 수치를 근거로 검색에서 제외했습니다. 최종 발표 후에는 누적 수치를 다시 확인해야 합니다. 근거는 `audit_pet_behavior_cumulative_2026.json`에 저장했습니다.

[한국마사회 누적 취득현황](https://www.horsepia.com/hp/pa/hq/HQ0010C_001_001_001.do)의 2012~2025년 합계는 말조련사 758명, 장제사 109명, 재활승마지도사 490명입니다. 이 3종도 공식 누적 수치가 1,000명 이하로 확인돼 검색에서 제외했습니다. 2026년 최종 합격 발표 후 재확인이 필요합니다. 근거는 `audit_horsepia_cumulative_2025.json`에 있습니다.

## 2026-12-01 보강

[금융위원회 공고](https://www.fsc.go.kr/po040200/88258)의 2027년 공인회계사 1차, 2차 시험과 [한국원산지정보원 공지](https://www.ftaedu.or.kr/bskin2/?boardDataIDX=5002&boardIDX=2&boardType=A&noticeYN=Y&page=201&type=view)의 원산지관리사, 원산지실무사 각 1회 시험을 추가했습니다. [보험개발원 공식 일정](https://certi.kidi.or.kr:10443/exam/exam-guide/schedule)의 2026년 보험계리사, 손해사정사, 보험중개사 과거 시험 6건도 기록했지만 지난 날짜를 다음 시험으로 표시하지 않습니다. [나무의사 시행기관](https://namudr.kifds.or.kr/customer/notice/noticeList.do?MENU_ID=G-01-00)은 현재 한국산림재난안전기술공단으로 확인했고 2027년 1차는 2월, 2차는 7월로만 예고돼 정확한 날짜는 넣지 않았습니다. 국가기술자격 11종의 빈 개요는 동일 종목명, 등급, 원본 해시가 일치하는 한국산업인력공단 공개 CSV의 수행직무로 보강했습니다.

[PQI 공식 상세](https://www.pqi.or.kr/inf/qul/infQulList.do) 3,736페이지를 등록번호, 자격명, 발급기관과 원문 해시로 검증해 등급 3,735건, 주무부처 3,735건, 직무내용 3,735건을 추가했습니다(`audit_pqi_recent_detail_pages_20261201.json`, `audit_pqi_recent_detail_gaps.json`). 현재 등록 민간자격 68,518건 중 개요, 등급, 주무부처 공란은 없고 직무내용 공란은 1건입니다. 이 1건은 공식 상세에도 직무내용이 없습니다. 홈페이지 공란 29,378건과 등록일자 공란 3,849건은 공식 상세에서 확인할 값이 없어 그대로 두었습니다. 등록일자는 [공공데이터포털 민간자격등록정보](https://www.data.go.kr/data/15075600/fileData.do)의 최신 2026년 상반기 파일에도 없는 최근 등록분이며, 상세 페이지에도 날짜가 표시되지 않습니다(`audit_pqi_registration_date_website_sources_20261201.json`). 확인한 상세 페이지의 일정란에서도 확정 시험일 후보는 없었습니다.

Q-Net 종목별 공식 기본정보에서 국가전문자격 개요 공란 100종을 종목 코드, 명칭, 공식 그룹 ID로 대조했습니다. 실제 개요 본문이 있는 57종과 수행직무에 검정시험 설명이 있는 한국어교육능력검정시험 1종을 원문에 근거한 짧은 설명으로 채웠습니다(`audit_qnet_professional_overviews_20261201.json`, `audit_qnet_korean_teacher_exam_overview_20261201.json`). [국시원 응급구조사](https://www.kuksiwon.or.kr/subcnt/c_2022/1/view.do?seq=7&itm_seq=17)와 [치과기공사](https://www.kuksiwon.or.kr/subcnt/c_2016/1/view.do?seq=7&itm_seq=10)의 공식 안내에는 2027년 일정이 아직 없어, 각각 현재 안내 페이지와 날짜가 공개되지 않았다는 설명을 연결했습니다(`audit_kuksiwon_two_unannounced_20261201.json`).

Q-Net 국가기술자격의 개요 공란 143건 중 종목코드가 연결된 93건을 공식 기본정보와 대조해 설명이 확인된 88건을 채웠습니다. 옛 자격명이 남은 원문 2건과 기본정보가 비어 있는 3건은 제외했습니다. Q-Net 코드가 없는 자격은 대한상공회의소 16종, 한국방송통신전파진흥원 16종의 공식 소개 및 수행직무를 정확히 대조해 추가했습니다. 게임, 영사, 서비스경험디자인, 빅데이터 분야 7종도 각 공식 페이지에서 확인해 채웠습니다. 국가기술 개요 공란은 16건으로 줄었습니다(`audit_qnet_technical_overviews_20261201.json`, `qnet_technical_reviewed_summaries_20261201.json`, `audit_nonqnet_technical_overviews_20261201.json`, `audit_nonqnet_technical_extra_overviews_20261201.json`).

[국시원 직종별 시험정보](https://www.kuksiwon.or.kr/cnt/c_1/view.do?seq=7)의 공식 개요와 수행직무가 정확히 일치한 국가전문 25종도 채웠습니다. [도로교통공단 운전면허 안내](https://www.safedriving.or.kr/dtGuide/selectDtGuide16.do?menuCd=MN-PO-1116)와 [교통안전공단 운수자격 안내](https://main.kotsa.or.kr/portal/contents.do?menuCode=01050200)를 대조해 운전면허, 버스, 화물, 택시 4종의 개요를 추가했습니다. 국가전문 개요 공란은 204건입니다(`audit_kuksiwon_professional_overviews_20261201.json`, `audit_transport_professional_overviews_20261201.json`).

## 발표용 주요 자격 일정 점검

2026-12-01에 IT 관련 주요 자격 20종과 그 밖의 많이 찾는 자격 23종의 다음 시험, 접수, 발표 단계와 공식 출처를 다시 점검했습니다(`audit_it_priority_schedule_recheck_20261201.json`, `audit_famous_nonit_schedule_20261201.json`). 초기 점검에서 IT 20종 중 13종, 그 밖의 23종 중 14종에는 향후 시험 날짜가 저장돼 있었습니다. 정보관리기술사 2027년 면접 3개 회차의 공식 접수 기간 두 구간씩을 원문과 대조해 추가했습니다(`audit_2027_technologist_oral_registration_20261201.json`). 컴퓨터활용능력 1·2급과 워드프로세서는 지역별 상시검정이므로 하나의 전국 공통 다음 날짜를 만들지 않았습니다. 검색 및 상세 화면은 자격별 공식 공고를 검증하지 못한 경우 `일정 확인 전`, 공식 자료를 확인했지만 확정 날짜가 없는 경우 `일정 공개 없음`, 예약형 종목은 `지역별 상시검정` 등으로 구분합니다.

같은 날 추가로 공개·확인된 공식 일정에서 **2027년 확정 시험 기록 114건**을 순증했습니다. 한국금융연수원 14개 등록자격 33건(`audit_kbi_2027_20261201.json`), 대한상공회의소 유통관리사 3건과 맞춤형화장품조제관리사 2건(`audit_korcham_2027_dec01_plan.json`), 한국방송통신전파진흥원 무선통신사·아마추어무선기사 하위 종목 72건(`audit_kca_professional_2027.json`), 대한검정회 한자급수자격검정 4건(`audit_daehan_hanja_2027_20261201.json`)입니다. 경영정보시각화능력 기존 8건은 대한상공회의소 최신 공고로 교체하면서 접수 마감일·발표일을 보완했으므로 순증에 넣지 않았습니다. 국가유산수리기능자 24종목에는 공식 사전공고의 **시험 기간**을 별도 저장하고, 종목별 정확한 시험일이 미공개임을 화면에 표시합니다(`audit_qnet_heritage_windows_2027.json`). DataQ의 2027 공고는 URL을 확인했지만 공식 사이트가 본문 접근을 막아 날짜 원문을 검증하지 못했습니다. 한국금융투자협회 연간 JSON에도 아직 2027년 행이 없습니다(`audit_it_2027_source_access_20261201.json`, `audit_kofia_2027_check_20261201.json`).

## 범위와 날짜의 의미

- **일정 수집 목표:** 현재 검색 가능한 자격 중 공식 출처에 이미 발표된 시험일을 저장합니다. 1~2년치 일정을 모든 자격에 채우는 기준은 없습니다. 공식 JSON 또는 API가 먼 날짜까지 제공하면 그 날짜도 수집하고, 현재 공개된 PDF, HTML, 이미지 공고의 날짜도 원본과 자격 등록번호를 확인해 저장합니다. 발표 전 일정과 시험장별 미예약 날짜는 추정하지 않습니다. 검색 항목 69,343개는 일정이 반드시 있어야 하는 종목 수가 아니므로 아래 저장률을 전체 일정 수집 완료율로 해석하지 않습니다.
- 현재 SQLite의 검색용 자격 목록은 **69,340건**입니다(민간 68,518, 2026년 현행 법령의 국가기술 541, 국가전문 281). 별도 공공 능력시험 3건을 더하면 검색 항목은 **69,343건**입니다. 국가전문 원본에서 `미운영`이라고 명시된 6건과 신규 검정 경로가 종료된 정수시설운영관리사 3급 Q-Net 항목 1건, 공식 누적 취득자 1,000명 이하로 확인된 국가전문자격 4건은 검색에서 제외했습니다. 이 수는 서로 다른 출처를 합친 검색용 레코드 수이며 국내 현행 자격의 공식 총계가 아닙니다. 국가전문 자료는 2024년 정보집을 바탕으로 하고 Q-Net 보강 종목도 있어, 나머지 모든 종목의 현재 시행 여부까지 보증하지는 않습니다.
- 민간자격 현재 등록 상태는 `python sync_pqi_registry.py --apply`로 [PQI 현재 검색 목록](https://www.pqi.or.kr/inf/qul/infQulList.do)을 전체 대조해 갱신합니다. 2026-12-01 화면에 표시된 68,519행 가운데 등록번호가 `미부여`인 1행은 유효 자격 ID로 연결하지 않고 원문과 페이지 해시와 함께 보관했습니다(`raw/pqi_current_20261201.json`). 유효 등록번호 68,518개가 중복 없이 DB와 일치하며 11월 28일 대비 신규, 목록 제외는 모두 0건입니다. 이전 DB 사본도 보관합니다. 과거에 현재 목록에서 빠진 382건은 `현재 등록 목록에 없음`으로 숨기되, 폐지, 취소라고 임의 판정하지 않습니다. PQI 등록 상태만으로 실제 시험 운영 여부나 시험일자는 확정되지 않습니다. 공식 목록이 제공한 상세 페이지 ID를 유효 등록번호 68,518개에 모두 연결했고 표본 5개는 페이지의 자격명과 등록번호까지 확인했습니다(`pqi_detail_links.json`, `audit_pqi_detail_links.json`). 이 링크는 등록정보의 출처이며 시험일을 증명하지 않습니다.
- **누적 취득자 1,000명 이하 제외 기준:** 공식 자료로 현재 종목별 누적 취득자 수가 1,000명 이하라고 확정된 경우에만 검색에서 숨깁니다. [Q-Net 통계연보](https://www.q-net.or.kr/man004.do?ARTL_SEQ=5267526&BOARD_ID=Q001&gSite=Q&id=man00402&notiType=10)와 [누적 취득자 수 API](https://www.data.go.kr/data/15039800/openapi.do)를 2025년까지 대조해 현행 국가기술 541종 중 531종의 근거를 저장했고, 367종은 1,000명 초과가 확정됐습니다. 나머지 164종과 미매칭 10종은 2026년 현재 누적 수치가 확인되지 않아 보류합니다. 2026년 API 조회는 0행입니다. [PQI](https://www.pqi.or.kr/inf/qul/infQulList.do)는 민간자격 4,997종의 **2025년 한 해 보고 취득자 수**를 제공하지만 현재 누적 수치가 아니며, 63,521종은 이 보고 수치도 없습니다. 따라서 2026-11-25 현재 이 기준으로 확정 제외한 자격은 4종입니다.
- 2026-12-01 기준 `schedule_coverage_audit.json`에서 **향후 정확한 시험일이 저장된 자격**은 Q-Net 연결 590개 중 556개, 그 밖의 국가자격 232개 중 116개, 민간자격 68,518개 중 303개입니다. 별도 공공 능력시험 3건에도 2027년 날짜가 있습니다. Q-Net 24개와 그 밖의 국가자격 1개는 종목별 확정일 대신 사전공고 시험 기간만 저장돼 있습니다. 날짜와 기간 모두 없는 Q-Net 종목은 10개이며 검색 시 공식 API도 확인합니다. 날짜가 없는 상태는 시험 미시행의 증거가 아닙니다. PQI 민간자격 등록정보에는 시험일이 없어서 기관별 공고와 수시 응시 방식을 별도로 검증해야 합니다. 2025년 보고 취득자 수가 1,000명 초과인 민간자격 151종의 확인 결과는 `audit_private_high_annual_recheck_20261125.json`에 기록했습니다. 이 연간 수치는 누적 취득자 제외 판단에 쓰지 않습니다. 확인된 2028년 **시험일**은 바리스타 일정 6건입니다.
- 2026-11-25 공식 JSON 점검은 `audit_official_json_future_20261125.json`에 기록했습니다. 당시 Q-Net 통합 API의 2028년 전체 조회와 KBI 2027년 일정 JSON은 각각 0건이었습니다. 2026-12-01 KBI 공식 JSON을 다시 확인해 새로 공개된 2027년 33행을 반영했습니다(`audit_kbi_2027_20261201.json`). KOFIA 공식 연간 JSON에는 2027년 행이 아직 없고(`audit_kofia_2027_check_20261201.json`), DataQ의 남은 2026년 공개 일정은 이미 연결돼 있습니다.
- Q-Net 공개 목록 613코드에는 2026년 현행 법령에 없는 과거 기술종목 22건이 섞여 있었습니다. 검색용 DB에서는 제외했고, 원본 목록과 검토 근거는 보존했습니다. 2027년 적용 종목표는 2026년 현재 목록에 적용하지 않습니다.
- 민간자격 `등록일자`는 해당 자격이 제도에 등록된 날짜입니다. 개인에게 자격증이 발급된 날짜가 아닙니다. 개인 발급일은 자격증 신청, 발급에 따라 달라서 모든 자격에 공통인 공개 일정으로 만들 수 없습니다. 화면에는 대신 **최종합격 발표일**과 발급 안내 링크를 구분해 표시합니다. [Q-Net 자격증 신청 안내](https://www.q-net.or.kr/isr001.do?id=isr00101)
- `시험일`은 하루일 수도, 여러 날의 시행 기간일 수도 있습니다. 상시시험은 지역, 시험장별 실제 예약일이 다를 수 있습니다. [Q-Net 상시시험 안내](https://www.q-net.or.kr/crf021.do?gSite=Q&id=crf02101&tabGb=sang)
- 국가전문자격과 민간자격은 시행기관이 다양하며 시험일정이 한 곳에 모여 있지 않습니다. 날짜가 없는 자격은 공식 자료에서 확인한 시험 방식, 예정 시기, 접근 제한 또는 기관별 확인 경로를 구분해 표시합니다.
- 시행기관은 주무부처와 구분합니다. 국가기술 541종목은 고용노동부 기관별 검정시행계획, 국가전문 Q-Net 보강 80종목은 개별 Q-Net 종목 상세의 `시행기관`을 확인했습니다. 등록 민간자격은 원본의 `자격관리기관`을 별도 이름으로 표시합니다.
- 한국사능력검정시험은 [국사편찬위원회](https://www.historyexam.go.kr/pageLink.do?link=examInfo), TOPIK은 [국립국제교육원](https://www.niied.go.kr/web/niied/contents/niied_topik), PSAT은 [인사혁신처](https://www.mpm.go.kr/mpm/comm/noti/mpmNotice/index.jsp?boardId=bbs_0000000000000205&category=&cntId=1135&mode=view&pageIdx=1)의 공식 자료로 확인했습니다. 이 3건은 검색 편의를 위한 `공공 능력시험` 분류이며 국가자격의 법정 총계에는 합치지 않습니다.

현재 수집 완료라고 볼 수는 없습니다. 2026-12-01 기준 종목별 정확한 미래 시험일이 없는 국가자격은 150개(Q-Net 연결 34, 그 밖의 국가자격 116)입니다. 이 가운데 25개는 사전공고 시험 기간만 있고 나머지 125개에는 날짜나 기간이 없습니다. 국가유산수리기능자 24개 하위종목에는 2027년 회차별 기간을 출처와 함께 연결했지만 종목별 정확한 시험일은 입력하지 않았습니다(`audit_qnet_heritage_windows_2027.json`). 국가전문 출처 메모와 원문은 `audit_qnet_professional_home_20261125.json`, `audit_qnet_professional_preplan_2027.json`, `audit_national_first55_20261125.json`, `audit_national_second_half_sources_20261125.json`에도 있습니다. 민간자격은 미래 시험 날짜가 없는 68,215개 중 상당수에 개별 공식 일정 공고가 연결되지 않았습니다(`audit_schedule_explanations_20261125.json`). 전체 68,518개 등록자격의 모든 발급기관 공고를 전수 확인한 상태는 아니며, 날짜를 찾지 못한 종목을 시험 미시행 또는 일정 없음으로 확정하지 않습니다.

## 정기 갱신에 필요한 공식 API

| 용도 | 공식 API | 비고 |
| --- | --- | --- |
| 국가자격 종목 코드, 이름 | [한국산업인력공단 종목 목록](https://www.data.go.kr/data/15003024/openapi.do) | 기술/전문 종목. 공단 시행 범위. |
| 필기, 실기 접수, 시험, 합격 발표 | [한국산업인력공단 통합 일정](https://www.data.go.kr/data/15074408/openapi.do) | 연도, 자격구분, 종목코드 조회. `serviceKey` 필요. |
| 종목별 시험과목, 검정방법 | [한국산업인력공단 자격정보](https://www.data.go.kr/data/15003003/openapi.do) | `serviceKey` 필요. |

공공데이터포털의 파일은 로그인 없이 받을 수 있지만, 운영용 API는 회원가입, 활용신청 후 인증키를 받아야 합니다. [행정안전부 안내](https://www.mois.go.kr/frt/sub/a02/openInfo_2/screen.do) API 키는 배포 앱에 포함하지 않고 서버에 보관합니다. 오늘 일부 Q-Net 구형 주소가 키 없이 응답했더라도 문서상 인증 필수이므로 배포 환경에서는 이를 보장된 동작으로 취급하지 않습니다.

로컬 서비스에서 `DATA_GO_KR_SERVICE_KEY`를 설정하면 Q-Net 종목의 단일 검색 결과와 상세 화면은 [공식 통합 일정 API](https://www.data.go.kr/data/15074408/openapi.do)를 종목 코드로 매번 조회합니다. 여러 종목의 검색 결과도 현재 페이지에 보이는 Q-Net 종목을 조회하며, 15분 안에 반복된 종목 조회는 확인 시각이 붙은 검증 결과를 재사용합니다. 연도와 자격구분 전체의 일정이 0건이면 그 범위의 종목별 호출은 생략합니다. 공식 API가 실제 시험 날짜를 반환하면 같은 회차와 시험 단계의 저장 일정만 대체하고, API에 아직 없는 다른 단계의 공식 공고는 저장본으로 유지하고 원문 출처를 함께 보여줍니다. 검색 호출은 최대 4건씩 병렬 실행하며 로컬 일일 850회 제한을 두어 공공데이터포털의 1,000회 한도를 보호합니다. 키가 없거나 조회 실패 또는 호출 제한이 발생하면 저장된 공식 자료를 출처와 함께 보여주고 API 조회 결과를 구분합니다. Q-Net 외 시행기관과 등록 민간자격은 이 API의 범위가 아니며 기관별 공식 공고를 따로 확인해야 합니다. 공식 응답도 원천의 오류나 이후 공고 변경 가능성을 없애지는 못합니다.

2026-12-01 현재 DB의 `exam_event`에는 총 **10,205건**이 있습니다. 2027년에 시험이 열리는 정확한 날짜 기록은 3,616건, 종목별 날짜가 미공개인 사전공고 시험 기간은 24건, 확인된 2028년 바리스타 시험일은 6건입니다. Q-Net 2026 일정 2,980건은 모두 자격 코드에 연결됐습니다. 2026 데이터 자격검정 원본 18행도 정확한 민간자격 3종목에 연결했으며 새 시험 행을 복제하지 않았습니다. `training_standard`는 630행 중 569행, `ncs_qualification_unit`은 10,064행 중 9,042행이 이름의 정확한 일치로 자격 목록에 연결됐습니다. 나머지는 원본 이름과 코드가 유지되며 추정 연결하지 않았습니다.

보건의료 일정 862행 가운데 자격명과 한국보건의료인국가시험원 시행기관이 정확히 일치하는 537행을 국가전문자격 20종목에 연결했습니다. 이름에 등급이나 시험 단계가 붙은 325행은 임의로 연결하지 않고 `health_event_link_audit.json`에 남겼습니다. 최신 보건의료 원본 시험일은 2026년 3월 4일이므로 이 연결만으로 새로운 다음 시험일이 생기지는 않습니다.

`audit_dates.py`가 합격 발표일이 시험일보다 앞서는 원본 일정 **4건**을 `quality_issues.json`에 표시했습니다. 값을 임의로 고치지 않았으며, 공식 시행기관에서 확인하기 전에는 확정된 일정처럼 보여주지 않아야 합니다.

## 다시 만드는 방법

Python 3에서 `pip install -r requirements.txt` 후 다음을 실행합니다.

```powershell
python collect_files.py
python collect_documents.py
python collect_qnet.py --year 2026
python build_catalog.py
python build_exam_events.py --include-qnet
python augment_qnet_catalog.py
python build_study_sources.py
python audit_current_law_2026.py
python apply_current_law_2026.py
python extract_law_fields_2026.py
python extract_moel_2026_institutions.py
python collect_qnet_institutions.py
python build_2027_pdf_events.py --import
python -X utf8 build_2027_other_grades.py --import
python link_bigdata_exam_events.py --apply
python link_health_exam_events.py --apply
python sync_professional_status.py
python sync_pqi_registry.py --apply
python build_pqi_detail_links.py --verify-online
python collect_acquisition_yearbook_2025.py --apply
python collect_acquisition_qnet_api_2025.py --apply
python collect_pqi_acquisition_2025.py --verify-high --apply
python build_2027_non_qnet_events.py --import
python collect_kuksiwon_2027.py --apply
python import_kuksiwon_caregiver_2027.py --apply
python collect_seaman_2027.py --apply
python import_kpc_2027.py --import
python import_kbs_korean_2027.py --import
python import_tax_society_2027.py --apply
python import_economics_tests_2027.py --import
python import_kait_2027.py --import
python import_moj_lawyer_2027.py --apply
python import_ybm_it_2027.py --import
python import_knou_konula_2027.py --import
python import_history_exam_2027.py --import
python import_kins_2027_licenses.py --apply
python import_qnet_patent_2027.py --apply
python import_qnet_welfare_2027.py --apply
python import_qnet_water_2027.py --apply
python import_samil_2027.py --import
python import_at_2027.py --import
python import_barista_2027.py --import
python import_cjshanja_2027.py --import
python import_hanja_specialist_2027.py --import
python link_dataq_private_events_2026.py --apply
python import_korcham_2027_notice.py --apply
python import_kuksiwon_pbt_2026_fall.py --apply
python import_kuksiwon_cbt_2026_fall.py --apply
python import_mafra_animal_health_2027.py --import
python import_kwwa_pipe_manager_2026_30.py --import
python import_qnet_youth_2026_interviews.py --import
python import_ifpk_afpk_2027.py --import
python import_kie_cs_2027.py --import
python import_ikpe_hanja_2027.py --import
python import_pskkc_stylist_2027.py --import
python import_kita_trade_2026_67.py --import
python import_hanja_daehan_2026_fall.py --import
python import_korcham_trade_2026_fall.py --import
python import_icqa_2026_december.py --import
python import_kofia_2026_winter.py --import
python import_aice_2026_winter.py --import
python import_hanja_eomun_2026_fall.py --import
python import_ctce_2026_2027.py --import
python import_kdima_dental_2026_winter.py --import
python import_kcoach_coaching_2026_2027.py --import
python import_abacus_2026_final.py --import
python import_cppg_2026_49.py --import
python import_kbia_cafe_2026_winter.py --import
python import_qnet_labor_2026_third.py --import
python import_counselors_interview_2026.py --import
python import_khta_horticultural_2027.py --import
python import_npkoles_exam_2026.py --import
python import_koles_exam_2026.py --import
python collect_kcg_lifeguard_2026_2027.py --apply
python import_kams_specialist_2027.py --apply
python import_fowi_forest_healing_2027.py --apply
python import_seaman_dec_2026.py --apply
python import_winz_wood_education_2026_13.py --apply
python import_ts_rail_windows_2026.py --apply
python import_kkf_groomer_applications_20261125.py --import
python import_khca_hospital_coordinator_2026_dec.py --import
python import_kaeia_erp_2026_dec.py --import
python apply_pet_behavior_cumulative_2026.py --apply
python import_kcg_boat_license_dec_2026.py --apply
python import_bcdm_disaster_expert_2026_66.py --apply
python import_kfsi_fire_safety_late_2026.py --apply
python import_marina_mechanic_dec_2026.py --apply
python import_national_second_half_20261125.py --apply
python fix_national_second_half_official_url_20261125.py --apply
python import_topas_online_test_20261125.py --import
python import_kobea_barista_2026.py --import
python import_brainsem_abacus_2026_27.py --import
python apply_horsepia_cumulative_2025.py --apply
python import_topas_reservation_online_test_20261125.py --import
python import_topas_reservation_recheck_20261127.py --import
python import_wta_international_instructor_2026.py --import
python import_hanc_q4_2026.py --import
python import_kma_climate_disclosure_2026.py --import
python import_private_seven_mju_realestate_20261125.py --apply
python import_caea_coffee_2026_2027.py --import
python import_caea_coffee_new_sites_20261127.py --import
python import_private_batch_d_kopei_2026.py --import
python build_private_batch_d_sources_20261127.py
python import_kauce_dongguk_53rd_2027.py --import
python build_private_batch_e_sources_20261127.py
python import_qnet_professional_preplan_2027.py --import
python import_qnet_technical_written_practical_2027.py --import
python build_qnet_professional_display_notes_20261125.py
python audit_private_high_annual_sources_20261128.py
python build_private_high_annual_sources_20261128.py
python audit_schedule_coverage.py
python audit_schedule_explanations.py
python audit_national_technical_missing.py
python audit_private_schedule_priority.py
python audit_dates.py
```

현재 Q-Net 구형 API는 올해 일정만 반환하므로 위 `2026` 명령은 2026년에 수집한 이 초기 스냅샷의 재현 절차입니다. `build_catalog.py`를 다시 실행하면 SQLite 전체가 교체되므로 뒤의 가져오기 명령도 순서대로 다시 실행해야 합니다. 2027년 PDF 가져오기 스크립트는 공식 파일 해시와 표 구조가 바뀌면 중단하고, 검증 기록을 `audit_2027_pdf_events.json`과 `audit_2027_other_grades.json`에 남깁니다. 공공데이터포털 통합 일정 API 인증키를 발급받으면 `DATA_GO_KR_SERVICE_KEY` 환경변수를 설정하고 `python collect_integrated_schedule.py 2027`을 실행해 연간 원본을 추가 수집할 수 있습니다. 로컬 웹 서비스는 `web/start_local.cmd`로 실행합니다. 데이터 파일과 SQLite DB는 크기가 커서 `.gitignore`에 넣었으며, 수집 스크립트와 출처 기록은 버전 관리할 수 있습니다.

Q-Net의 종목별 변천과정 원문 613건은 `python collect_qnet_histories.py`로 다시 수집할 수 있습니다. 생성되는 별칭 후보는 분할, 통합을 포함하므로 자동 적용하지 않습니다. 검색에 반영한 이전 명칭과 약칭은 `web/search_aliases.json`에 대상과 근거를 명시했습니다.

SQLite의 주요 테이블은 `qualification`(자격 목록), `exam_event`(접수, 시험, 발표 일정), `qnet_catalog_map`(Q-Net 코드 연결), `training_standard`, `ncs_qualification_unit`(공식 학습 기준), `source_dataset`(출처, 원본 해시)입니다.

## 배포 방향

시험 일정이 바뀌면 공식 원문을 검증하고 새 데이터 패키지를 배포하는 **웹앱**입니다. `python build_release.py`가 DB와 필요한 코드만 묶고, 배포본은 Waitress 서버를 HTTPS 프록시 뒤에서 실행합니다. Q-Net API 인증키는 서버 환경변수에만 둡니다. 실제 공개 호스팅의 도메인과 운영 환경은 아직 설정되지 않았으며, 절차와 점검 기준은 [RELEASE.md](RELEASE.md)에 있습니다. 설치 사용성이 필요하면 추후 [PWA](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable)를 추가할 수 있습니다.
