# Flask + MongoDB on Kubernetes (Minikube)

This project deploys a Python Flask application connected to an authenticated MongoDB database on a local Kubernetes cluster (Minikube), including persistent storage, internal/external services, resource management, and CPU-based Horizontal Pod Autoscaling (HPA).

## Project Structure

```text
.
├── app.py                     # Flask application with MongoDB auth support
├── requirements.txt           # Python dependencies
├── Dockerfile                 # Container definition for Flask app
├── .env.example               # Example local environment variables
├── k8s/
│   ├── mongo-secret.yaml      # MongoDB root credentials
│   ├── mongo-pv-pvc.yaml      # PersistentVolume and PersistentVolumeClaim
│   ├── mongo-service.yaml     # Headless internal Service for MongoDB StatefulSet
│   ├── mongo-statefulset.yaml # MongoDB StatefulSet with auth & persistence
│   ├── flask-deployment.yaml  # Flask Deployment (2 replicas)
│   ├── flask-service.yaml     # External NodePort service for Flask
│   └── flask-hpa.yaml         # HorizontalPodAutoscaler (2-5 replicas at 70% CPU)
└── README.md
```

---

## 1. Build the Docker Image & Start Minikube

1. **Start Minikube and enable Metrics Server** (required for HPA):
   ```bash
   minikube start
   minikube addons enable metrics-server
   ```

2. **Build the Docker image**:
   ```bash
   docker build -t flask-mongodb-app:latest .
   ```

3. **Load the image into Minikube (required for local deployment)** — or push to Docker Hub:
   - **Option A — Load directly into Minikube** (matches `imagePullPolicy: IfNotPresent` in `k8s/flask-deployment.yaml`):
     ```bash
     minikube image load flask-mongodb-app:latest
     ```
   - **Option B — Push to Docker Hub**:
     ```bash
     docker login
     docker tag flask-mongodb-app:latest <your-dockerhub-username>/flask-mongodb-app:latest
     docker push <your-dockerhub-username>/flask-mongodb-app:latest
     ```
     *(If using Docker Hub, update `image:` in `k8s/flask-deployment.yaml` to `<your-dockerhub-username>/flask-mongodb-app:latest`.)*

---

## 2. Deploy on Minikube

1. **Set your MongoDB password** in `k8s/mongo-secret.yaml` by replacing `<YOUR_MONGO_PASSWORD>` with a strong password of your choice.

2. **Important Note on MongoDB Initialization**:
   MongoDB's `MONGO_INITDB_ROOT_USERNAME` and `MONGO_INITDB_ROOT_PASSWORD` environment variables **only take effect when the `/data/db` directory is empty** (first initialization). If you previously ran MongoDB against `/mnt/data/mongodb` on the Minikube node without authentication, clear that directory before deploying:
   ```bash
   minikube ssh "sudo rm -rf /mnt/data/mongodb/*"
   ```

3. **Apply all Kubernetes manifests**:
   ```bash
   kubectl apply -f k8s/
   ```

4. **Verify all resources are running**:
   ```bash
   kubectl get all,pv,pvc,hpa
   ```

5. **Access the Flask application**:
   ```bash
   minikube service flask-service
   ```
   Or retrieve the URL without opening a browser:
   ```bash
   minikube service flask-service --url
   ```

---

## 3. Kubernetes DNS Resolution

Kubernetes runs an internal DNS server (**CoreDNS**) in the `kube-system` namespace. Every `Service` created in a cluster is automatically assigned a DNS A/AAAA record following the pattern:

```text
<service-name>.<namespace>.svc.cluster.local
```

- When pods in the **same namespace** (e.g., `default`) communicate, they can use the short service name directly: `mongodb-service`.
- Because `mongodb-service` is configured as a **headless Service** (`clusterIP: None`) for the `StatefulSet`, CoreDNS resolves `mongodb-service` (and the stable pod DNS `mongodb-0.mongodb-service.default.svc.cluster.local`) directly to the `mongodb-0` pod IP on port `27017`, without proxying through a virtual ClusterIP.
- In `k8s/flask-deployment.yaml`, the Flask pods receive:
  - `MONGO_HOST=mongodb-service`
  - `MONGO_PORT=27017`
  - `MONGO_USERNAME` and `MONGO_PASSWORD` from `mongo-secret`
- `app.py` builds the authenticated connection string:
  `mongodb://<username>:<password>@mongodb-service:27017/?authSource=admin`

---

## 4. Resource Requests and Limits

Both the Flask (`k8s/flask-deployment.yaml`) and MongoDB (`k8s/mongo-statefulset.yaml`) pods are configured with:
- **Requests**: `cpu: 200m` (`0.2` CPU), `memory: 250Mi`
- **Limits**: `cpu: 500m` (`0.5` CPU), `memory: 500Mi`

### Why Use Requests and Limits?
- **Resource Requests** tell the Kubernetes `kube-scheduler` the minimum CPU and memory a pod needs. A node must have at least this much unallocated capacity to schedule the pod. Requests are also used by the **HPA** as the denominator for calculating CPU utilization percentages (e.g., `70%` of `200m` = `140m`).
- **Resource Limits** cap the maximum CPU and memory a container can consume. If a container exceeds its CPU limit, it is throttled; if it exceeds its memory limit, it is terminated (`OOMKilled`). This prevents a single runaway container from starving other workloads on the node.

---

## 5. Design Choices

| Component | Choice | Alternatives Considered | Why This Choice |
| :--- | :--- | :--- | :--- |
| **MongoDB Workload** | `StatefulSet` | `Deployment` | Databases require stable network identities (`mongodb-0`), ordered startup/shutdown, and predictable persistent storage binding. A `Deployment` treats pods as stateless and interchangeable. |
| **MongoDB Service** | Headless `ClusterIP` (`clusterIP: None`) | Standard `ClusterIP`, `NodePort`, `LoadBalancer` | The assignment requires MongoDB to be accessible **only within the cluster**, and a `StatefulSet` pairs with a headless Service (`clusterIP: None`) so CoreDNS resolves directly to stable pod DNS/IP (`mongodb-0.mongodb-service`). |
| **Flask Service** | `NodePort` | `ClusterIP`, `LoadBalancer`, `Ingress` | `NodePort` works out of the box on Minikube (`minikube service flask-service`) without needing an external cloud load balancer or extra Ingress controller setup, while exposing the app both internally and from the host machine. |
| **Credentials** | Kubernetes `Secret` | Plain env vars in YAML, `ConfigMap` | `Secret` decouples sensitive credentials from pod specs and avoids committing plain credentials directly inside Deployment/StatefulSet definitions. |
| **Storage** | `PersistentVolume` (`hostPath`) + `PersistentVolumeClaim` | `emptyDir`, dynamic `StorageClass` | `emptyDir` loses data when a pod restarts. An explicit `PV` + `PVC` directly satisfies the assignment requirement and persists `/data/db` across pod deletions on Minikube. |

---

## 6. Testing Scenarios & Observed Results

### A. Database Interaction & Persistence
1. **Tested `GET /`, `POST /data`, and `GET /data`** via `kubectl port-forward svc/flask-service 5000:5000`:
   ```powershell
   curl.exe http://localhost:5000/
   curl.exe -X POST -H "Content-Type: application/json" -d '{\"sampleKey\":\"sampleValue\"}' http://localhost:5000/data
   curl.exe http://localhost:5000/data
   ```
   **Observed output**:
   ```text
   Welcome to the Flask app! The current time is: 2026-12-24 10:07:01.663724
   {"status":"Data inserted"}
   [{"sampleKey":"sampleValue"}]
   ```

   **Browser Screenshots**:
   - `GET /`:
     ![Flask root endpoint](screenshots/flask-root.png)
   - `GET /data`:
     ![Flask data endpoint](screenshots/flask-data.png)

2. **Tested persistence across MongoDB pod deletion**:
   ```powershell
   kubectl delete pod mongodb-0
   kubectl wait --for=condition=Ready pod/mongodb-0 --timeout=120s
   curl.exe http://localhost:5000/data
   ```
   **Observed output**:
   - `pod "mongodb-0" deleted from default namespace`
   - After `mongodb-0` recreated, `GET /data` still returned:
     ```text
     [{"sampleKey":"sampleValue"}]
     ```

3. **Verified MongoDB authentication enforcement**:
   ```powershell
   kubectl exec mongodb-0 -- mongosh --quiet --eval "db.adminCommand('listDatabases')"
   ```
   **Observed output**:
   ```text
   MongoServerError: Command listDatabases requires authentication
   ```

### B. Horizontal Pod Autoscaler (HPA) Load Test
1. **Watched HPA** (`kubectl get hpa -w`) while running a **20-worker concurrent load generator**:
   ```powershell
   kubectl run load-generator --rm -i --tty --image=busybox:1.36 -- /bin/sh -c 'for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do (while true; do wget -q -O- http://flask-service:5000/ >/dev/null; done) & done; wait'
   ```
   **Observed HPA progression**:
   ```text
   NAME        REFERENCE              TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
   flask-hpa   Deployment/flask-app   cpu: 105%/70%   2         5         3          6m58s
   flask-hpa   Deployment/flask-app   cpu: 52%/70%    2         5         3          7m
   flask-hpa   Deployment/flask-app   cpu: 59%/70%    2         5         3          8m1s
   flask-hpa   Deployment/flask-app   cpu: 104%/70%   2         5         3          9m2s
   flask-hpa   Deployment/flask-app   cpu: 104%/70%   2         5         5          9m17s
   flask-hpa   Deployment/flask-app   cpu: 84%/70%    2         5         5          10m
   flask-hpa   Deployment/flask-app   cpu: 68%/70%    2         5         5          10m
   ```
   Under sustained load, `flask-app` scaled from `2` -> `3` -> `5` replicas (`maxReplicas`), bringing CPU utilization down from `104%/70%` to `68%/70%`. Once `load-generator` was deleted, `flask-hpa` began scaling back down.

   The screenshots below are from a second, later load test run.

   **HPA Scaling Screenshots**:
   - **HPA holding 5 replicas under load**:
     ![HPA holding 5 replicas under load](screenshots/hpa-scaling.png)
   - **Five Flask pods during the load test**:
     ![Five Flask pods during the load test](screenshots/hpa-pods.png)

### C. Issues Encountered & Resolutions
1. **Single-worker load generator did not trigger HPA**: A single sequential `wget` loop only generated `1m–2m` CPU per pod (`0%/70%` in HPA) because `GET /` is lightweight. Switching to 20 concurrent background `wget` loops pushed CPU to `105%/70%` and triggered scaling.
2. **Brief `Connection refused` during pod scale-up**: When HPA spun up new `flask-app` replicas, `wget` briefly received `wget: can't connect to remote host (10.104.122.176): Connection refused` because Kubernetes routed traffic to the new pods before Flask finished binding to port `5000`. Adding `readinessProbe` and `livenessProbe` (`httpGet` on `/` port `5000`) to `k8s/flask-deployment.yaml` resolved this so new pods only receive traffic once ready.
3. **PowerShell / Windows `minikube service --url`**: On Windows with Minikube's Docker driver, `minikube service flask-service --url` requires keeping the terminal open for the tunnel, whereas `kubectl port-forward svc/flask-service 5000:5000` provided a reliable local endpoint on `http://localhost:5000`.
