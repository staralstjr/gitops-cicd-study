# CronJob 이관 레퍼런스 (VM cron → Kubernetes CronJob)

VM(crontab)에서 돌던 **스케줄 배치 작업**을 쿠버네티스 **CronJob**으로 옮기는
**실행 가능한 레퍼런스**. 예시 워크로드(toy)로 전 과정을 검증할 수 있으며,
읽는 사람은 `app/`의 워크로드만 자기 것으로 교체하면 된다.

> 개념 설명은 [`docs/concept-08-k8s-cronjob-migration.md`](../../docs/concept-08-k8s-cronjob-migration.md) 참고.

---

## 이 작업은 무엇이며, 왜 Argo CD에 연결하는가

### 무엇을 하는가
서버(VM)의 `crontab`으로 실행되던 **스케줄 배치 작업**을, 쿠버네티스에서 실행되도록 옮기고
**Argo CD(GitOps)** 로 배포한다. 구체적으로:

1. 작업 코드를 **컨테이너 이미지**로 패키징한다.
2. 쿠버네티스 **CronJob** 리소스로 "언제·어떻게 실행할지"를 선언한다.
3. 설정을 **ConfigMap**(비민감) / **Secret**(민감, SealedSecret으로 암호화)으로 분리한다.
4. 이 매니페스트들을 **Git 저장소**에 저장한다.
5. **Argo CD** 가 저장소를 감시하여, 클러스터를 Git에 선언된 상태와 일치시킨다.

### 왜 Argo CD에 연결하는가
Argo CD가 없으면, 사람이 `kubectl apply`를 수동으로 실행해 배포한다. 이 방식의 문제:

- **배포 상태의 단일 기준이 없다** — 누가 언제 무엇을 apply 했는지 기록이 없어, 지금 클러스터에 무엇이 떠 있는지 정확히 알기 어렵다.
- **수동이라 실수·누락이 생긴다** — 올바른 파일을 올바른 클러스터에 적용하는 것을 매번 사람이 챙겨야 한다.
- **드리프트를 감지·교정하지 못한다** — 누군가 클러스터를 직접 변경해도 알아채거나 되돌릴 수 없다.
- **자동화가 없다** — 모든 변경에 사람의 명령이 필요하다.

Argo CD는 **Git을 유일한 기준(single source of truth)** 으로 삼고, 클러스터를 그 상태에 **지속적으로 일치**시켜 이 문제들을 해결한다:

- **자동 배포** — 매니페스트를 커밋·푸시하면 Argo CD가 변경을 감지해 클러스터에 반영한다.
- **자가 교정(self-heal)** — 클러스터가 Git과 달라지면 감지하고 Git 상태로 되돌린다.
- **추적·감사 가능** — 모든 배포 변경이 Git 커밋 이력으로 남는다(누가·언제·무엇을).
- **최소 접근** — 배포가 "Git을 바꾸는 것"이 되므로, 클러스터에 직접 접근할 필요가 줄어든다.

정리하면, **배포를 선언적·자동화·추적가능·자가수정 방식으로 만들기 위해** Argo CD를 연결한다.

---

## 구성

```
cronjob-migration/
├── app/
│   ├── main.py           # 예시 배치 워크로드 (환경변수·stdout 로깅·외부호출·종료)
│   └── requirements.txt
├── Dockerfile            # 컨테이너 레시피 (python:3.12-slim)
├── k8s/
│   └── cronjob.yaml      # CronJob 매니페스트
└── README.md
```

---

## 로컬에서 실행하기 (검증 절차)

### 1. 이미지 빌드
```bash
docker build -t cronjob-example .
docker run --rm cronjob-example         # 컨테이너 단독 실행 확인
```

### 2. 로컬 K8s 클러스터 (kind)
```bash
brew install kind
kind create cluster --name devcluster   # 클러스터 생성 (kubectl 컨텍스트 자동 전환)
kubectl get nodes                        # devcluster-control-plane Ready 확인
```

### 3. 이미지를 클러스터에 주입 (★ 핵심 단계)
```bash
kind load docker-image cronjob-example:latest --name devcluster
```

### 4. 배포 & 실행
```bash
kubectl apply -f k8s/cronjob.yaml
kubectl get cronjob

# 스케줄을 기다리지 않고 즉시 1회 실행 (테스트)
kubectl create job --from=cronjob/cronjob-example manual-test
kubectl get pods
kubectl logs job/manual-test
```

기대 출력:
```
[<UTC time>] job start — JOB_MESSAGE=hello from kubernetes
[<UTC time>] external call ok — 나가는 IP: <ip>
[<UTC time>] job done ✅
```

---

## 설정 주입 (ConfigMap · Secret · SealedSecret)

설정은 이미지에 굽지 않고 **실행 시점에 주입**한다 (build once, inject at runtime).

- **ConfigMap** — 비민감 설정(예: `JOB_MESSAGE`). 커밋 가능 → `k8s/configmap.yaml`
- **Secret** — 민감 값(API 키·비밀번호·토큰). 이미지·매니페스트에 평문으로 두지 않는다.

CronJob은 `envFrom`으로 둘을 주입받는다:
```yaml
envFrom:
  - configMapRef: { name: cronjob-example-config }
  - secretRef:    { name: cronjob-example-secret }
```

### Secret 제공 — 두 가지 방법

**① 로컬/개발 — `kubectl create secret`** (파일로 커밋하지 않음)
```bash
kubectl create secret generic cronjob-example-secret \
  --from-literal=DUMMY_API_KEY=<value>
```

**② 운영/GitOps — SealedSecret** (암호화해서 커밋)

일반 Secret은 base64일 뿐 암호화가 아니므로 git에 올리면 위험하다.
`kubeseal`로 암호화한 **SealedSecret**만 커밋한다.

```bash
# 1) 컨트롤러 설치 (클러스터 내 복호화 담당)
kubectl apply -f https://github.com/bitnami-labs/sealed-secrets/releases/latest/download/controller.yaml
# 2) kubeseal 설치
brew install kubeseal
# 3) 평문 Secret(임시) → 암호화
kubectl create secret generic cronjob-example-secret \
  --from-literal=DUMMY_API_KEY=<value> --dry-run=client -o yaml > /tmp/secret.yaml
kubeseal --format yaml < /tmp/secret.yaml > k8s/sealed-secret.yaml   # 커밋 안전
# 4) 적용 → 컨트롤러가 실제 Secret 자동 생성
kubectl apply -f k8s/sealed-secret.yaml
kubectl get secret cronjob-example-secret     # 자동 생성 확인
```

```
평문 Secret ──kubeseal(암호화)──▶ SealedSecret (커밋 안전)
                                     │ 클러스터 내부
                                     ▼
                          컨트롤러가 복호화 → 실제 Secret → Pod 주입
```

> 회사 클러스터에선 컨트롤러가 별도 네임스페이스에 있을 수 있어
> `kubeseal --controller-namespace=<ns> --controller-name=<name>` 로 지정한다.

---

## 트러블슈팅 기록

### 문제: `ErrImageNeverPull`

`imagePullPolicy: Never`로 배포했더니 Pod가 `ErrImageNeverPull` 상태.

**원인:** 쿠버네티스 노드는 로컬 Docker와 **분리된 자체 이미지 저장소**를 가진다.
`imagePullPolicy: Never`(레지스트리에서 받지 않음)인데 노드에 이미지가 없어 실행 불가.
특히 Docker Desktop 내장 쿠버네티스(kind 기반)의 노드는 호스트의 `docker ps`에도
노출되지 않아, 로컬 빌드 이미지를 주입하기 어려웠다.

**해결: `kind` 사용 + `kind load`**

- **`kind` (Kubernetes IN Docker)**: 도커 컨테이너로 쿠버네티스 클러스터를 띄우는 도구.
  로컬 개발·테스트·CI에서 표준으로 쓰인다. `brew install kind`.
- **`kind load docker-image <image> --name <cluster>`**: 로컬에서 빌드한 이미지를
  **레지스트리 없이** kind 클러스터 노드의 컨테이너 런타임에 **직접 주입**한다.
  → 이 한 줄로 `ErrImageNeverPull` 해결.

```bash
kind load docker-image cronjob-example:latest --name devcluster
```

**개념적 의미:** "클러스터가 이미지를 어떻게 얻는가"의 문제다.
- 실무(운영): 이미지를 **레지스트리(NCR 등)에 push → K8s가 pull** (`imagePullPolicy: IfNotPresent/Always`)
- 로컬 데모: 레지스트리 없이 **`kind load`로 직접 주입** (`imagePullPolicy: Never`)

둘 다 결국 "노드가 실행할 이미지를 노드가 접근 가능한 곳에 둔다"는 같은 원리다.

---

## 사용한 도구/패키지

| 도구 | 용도 |
|------|------|
| Docker | 이미지 빌드·실행 |
| **kind** | 로컬 쿠버네티스 클러스터 (`kind load`로 로컬 이미지 주입) |
| kubectl | 클러스터 제어 (apply / get / logs / create job) |
| **kubeseal** + Sealed Secrets 컨트롤러 | 시크릿을 암호화해 git에 안전하게 커밋 (운영 GitOps 방식) |

---

## 실제(운영) 환경으로 옮길 때

로컬의 `kind load` 자리에 **레지스트리 push → pull** 이 들어가고, 배포는 GitOps로 한다.

```
이미지 빌드 → 레지스트리(NCR) push
  → 인프라 레포에 CronJob(+ SealedSecret) 매니페스트 추가
  → Argo CD가 동기화 → 클러스터에 배포
```

> 개념: [concept-01(레지스트리)](../../docs/concept-01-container-image-registry.md),
> [concept-02(Argo CD)](../../docs/concept-02-gitops-argocd.md),
> [concept-08(CronJob 이관)](../../docs/concept-08-k8s-cronjob-migration.md)
