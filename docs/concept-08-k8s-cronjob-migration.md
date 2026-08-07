# 개념 08 — VM cron → K8s CronJob 이관 (배치 워크로드)

> 기존에 서버(VM)의 crontab으로 돌던 **스케줄 기반 데이터 파이프라인**을,
> 쿠버네티스 **CronJob**으로 옮기고 GitOps(Argo CD)로 배포하는 방법.
> (일반화: 실제 호스트·자격증명·내부 정보는 `<placeholder>`)

선행 개념: [concept-05-kubernetes-resources.md](concept-05-kubernetes-resources.md), [concept-02-gitops-argocd.md](concept-02-gitops-argocd.md)

---

## 1. 배경 — VM cron의 한계

배치 작업(정해진 시간에 스크립트 실행)을 VM에서 crontab으로 운영하면:

```
서버에 SSH → crontab 등록 → 서버가 그 시간에 스크립트 직접 실행
```

문제:
- 서버 환경(런타임·라이브러리)을 사람이 수동 세팅·관리
- 배포/실행이 다른 서비스와 **분리된 방식** (일관성 없음)
- 스케일·모니터링·재시도를 직접 구현
- 서버 자체가 유지 비용

→ 이미 K8s(+GitOps)를 쓰는 조직이라면, 배치도 **K8s CronJob**으로 통일하는 것이 자연스럽다.

---

## 2. CronJob 개념 — "배치의 K8s 버전"

`Deployment`가 **계속 떠 있는 서비스**용이라면, `CronJob`은 **실행하고 종료하는 배치**용이다.

```
CronJob ──(스케줄 도래)──▶ Job ──▶ Pod (컨테이너 실행 → 완료 후 종료)
```

- **Deployment**: Pod를 영구 유지 (죽으면 재생성) — 웹서버
- **Job**: Pod를 **끝까지 1회 실행**되도록 보장하는 리소스
- **CronJob**: 그 Job을 **스케줄로 반복** 생성

---

## 3. VM cron 요소 → K8s 매핑

기존 cron 스크립트의 요소가 CronJob 필드로 거의 1:1 대응된다.

| VM cron | K8s CronJob | 비고 |
|---------|-------------|------|
| `crontab: 30 7,21 * * *` | `spec.schedule` | **타임존 주의** (아래) |
| `flock` (중복 실행 방지) | `concurrencyPolicy: Forbid` | 이전 실행 중이면 새 실행 스킵 |
| `.env` 파일 (DB·API키·토큰) | **Secret / SealedSecret** | 민감정보 (concept-05) |
| 비민감 설정 | ConfigMap | |
| 파일 로그(`logs/*.log`) | **stdout/stderr** | `kubectl logs` / 로그 수집기 |
| 서버에 런타임·CLI 설치 | **컨테이너 이미지에 포함** | Dockerfile |
| `./run job` 실행 | `command`/`args` | |

---

## 4. 매니페스트 예시 (일반화)

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: <job-name>
spec:
  schedule: "30 7,21 * * *"        # 매일 07:30, 21:30
  timeZone: "Asia/Seoul"           # (K8s 1.27+) 없으면 UTC 기준
  concurrencyPolicy: Forbid        # 이전 실행 중이면 스킵 (flock 대체)
  successfulJobsHistoryLimit: 3
  failedJobsHistoryLimit: 3
  jobTemplate:
    spec:
      backoffLimit: 0              # 재시도 횟수 (배치 성격에 맞게)
      template:                    # Pod 설계도 (concept-05의 template)
        spec:
          restartPolicy: Never     # Never | OnFailure
          containers:
            - name: <job-name>
              image: <registry>/<image>:<tag>
              command: ["./run", "job"]
              envFrom:
                - secretRef:
                    name: <job>-secret     # 자격증명 (SealedSecret)
                - configMapRef:
                    name: <job>-config     # 비민감 설정
```

### 핵심 필드

| 필드 | 의미 |
|------|------|
| `schedule` | cron 표현식. `timeZone` 미지정 시 **UTC** 기준이므로 KST는 -9h 필요 (실수 잦음) |
| `concurrencyPolicy` | `Allow`(기본) / `Forbid`(겹치면 스킵) / `Replace`(기존 종료 후 새로) |
| `restartPolicy` | Pod 실패 시: `Never` / `OnFailure` |
| `backoffLimit` | Job 재시도 횟수 |
| `*JobsHistoryLimit` | 지난 Job 보관 개수 (로그 확인용) |

---

## 5. 배포는 기존 GitOps 재활용

CronJob도 하나의 K8s 리소스이므로, 앱(Deployment)과 동일하게 배포한다.

```
인프라 레포에 CronJob(+ Secret/ConfigMap) 매니페스트 추가
  → Argo CD가 감지 → 클러스터에 동기화
```

→ **새 파이프라인을 만들 필요 없이** 기존 Argo CD 흐름을 그대로 사용 (concept-02, 06).

---

## 6. 이관 순서

```
1. 컨테이너화        Dockerfile 작성 (런타임 + 의존성 + 실행에 필요한 CLI 포함)
2. 빌드 & 푸시       이미지 build → 레지스트리 push (SHA 태그 권장, concept-01)
3. 매니페스트 작성   CronJob + Secret(SealedSecret) + (필요시) ConfigMap
4. GitOps 반영       인프라 레포에 추가 → Argo CD Application 등록 → sync
5. 검증             kubectl get cronjob / kubectl get jobs / kubectl logs
```

### 이관 시 흔한 체크포인트

- **타임존**: `timeZone` 설정 or UTC 환산 확인.
- **중복 실행**: 장시간 배치면 `concurrencyPolicy: Forbid`.
- **로그**: 파일 로그 → stdout으로 (K8s 관례).
- **네트워크**: Job Pod가 대상 DB/외부 API에 도달 가능한지 (방화벽/보안그룹).
- **시크릿**: 절대 이미지·매니페스트에 평문 금지 → SealedSecret.
- **자원**: `resources.requests/limits`로 RAM 스파이크 대비(무거운 배치).

---

## 7. 검증 명령

```bash
kubectl get cronjob <job-name>            # 스케줄·마지막 실행 확인
kubectl get jobs                          # 생성된 Job들
kubectl get pods                          # 실행/완료된 Pod
kubectl logs job/<job-name>-<id>          # 로그
kubectl create job --from=cronjob/<job-name> <manual-run>   # 수동 즉시 실행(테스트)
```

---

## 8. 요약

1. CronJob = 스케줄로 Job→Pod를 실행하고 종료하는 배치 리소스 (Deployment의 배치 버전).
2. VM cron 요소(`flock`·`.env`·스케줄·로그)가 CronJob 필드로 1:1 대응된다.
3. `timeZone`·`concurrencyPolicy`가 이관 시 핵심 체크포인트.
4. 배포는 기존 Argo CD/GitOps를 그대로 재활용한다.
5. 순서: 컨테이너화 → 빌드/푸시 → 매니페스트 → GitOps sync → 검증.
