"""Role- and difficulty-aware AI interview question generator (GPT-4o + 10-per-tier built-in bank)."""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any

from matching.normalizer import normalize_skills
from interview.mcq_bank import get_mcq_questions

logger = logging.getLogger(__name__)

SUPPORTED_ROLES = [
    "Data Scientist",
    "Backend Developer",
    "Cloud Engineer",
    "AI Engineer",
    "Business Analyst",
    "DevOps Engineer",
]

VALID_DIFFICULTIES = ("Easy", "Medium", "Hard")
VALID_QUESTION_TYPES = ("open_ended", "mcq", "mixed")
MIN_QUESTIONS = 1
MAX_QUESTIONS = 10


def normalize_question_type(raw: str | None) -> str:
    clean = (raw or "open_ended").strip().lower().replace("-", "_").replace(" ", "_")
    if clean in {"mcq", "multiple_choice"}:
        return "mcq"
    if clean == "mixed":
        return "mixed"
    return "open_ended"

_QUESTION_BANK: dict[str, dict[str, list[dict[str, Any]]]] = {
    "Data Scientist": {
        "Easy": [
            {
                "question": "Explain the difference between supervised and unsupervised learning, and give one real-world use case for each.",
                "category": "ML Fundamentals",
                "expected_concepts": ["Labeled Data", "Classification", "Regression", "Clustering", "Target Variable"],
            },
            {
                "question": "Why do we split a dataset into training, validation, and test sets, and what happens if data leaks between them?",
                "category": "Model Validation",
                "expected_concepts": ["Train Test Split", "Overfitting", "Data Leakage", "Generalization", "Hyperparameters"],
            },
            {
                "question": "How do you handle missing values and outliers during exploratory data analysis in Python/Pandas?",
                "category": "Data Preparation",
                "expected_concepts": ["Imputation", "Median", "Dropna", "Outliers", "Distribution"],
            },
            {
                "question": "When would you choose Precision vs Recall vs F1-Score to evaluate a binary classifier?",
                "category": "Evaluation Metrics",
                "expected_concepts": ["False Positives", "False Negatives", "Precision", "Recall", "Imbalanced Classes"],
            },
            {
                "question": "Write or describe a SQL query to find the top 3 highest-paid employees per department.",
                "category": "SQL & Analytics",
                "expected_concepts": ["Window Function", "ROW_NUMBER", "RANK", "PARTITION BY", "ORDER BY"],
            },
            {
                "question": "Explain the difference between standardization (Z-score scaling) and min-max normalization, and which models require feature scaling.",
                "category": "Feature Engineering",
                "expected_concepts": ["StandardScaler", "MinMaxScaler", "Distance Metrics", "Gradient Descent", "Tree Models"],
            },
            {
                "question": "What is the difference between correlation and causation, and how can confounding variables mislead an analysis?",
                "category": "Statistics",
                "expected_concepts": ["Confounder", "Correlation Coefficient", "Randomized Experiment", "Spurious Correlation"],
            },
            {
                "question": "How do one-hot encoding and ordinal encoding differ when preparing categorical features for ML models?",
                "category": "Feature Engineering",
                "expected_concepts": ["Categorical Variables", "Dummy Trap", "Ordinal Order", "High Cardinality", "Sparsity"],
            },
            {
                "question": "Explain what a confusion matrix is and how ROC-AUC summarizes classifier performance across thresholds.",
                "category": "Evaluation Metrics",
                "expected_concepts": ["True Positive Rate", "False Positive Rate", "Decision Threshold", "ROC Curve", "AUC"],
            },
            {
                "question": "Why is vectorization in NumPy and Pandas significantly faster than iterating over DataFrame rows with Python loops?",
                "category": "Python Performance",
                "expected_concepts": ["Vectorization", "Contiguous Memory", "C Extensions", "Broadcasting", "Latency"],
            },
        ],
        "Medium": [
            {
                "question": "How does k-fold cross-validation prevent overfitting, and when would you switch to stratified or time-series splits?",
                "category": "Model Validation",
                "expected_concepts": ["Cross-Validation", "Stratified", "Class Imbalance", "Temporal Leakage", "Variance"],
            },
            {
                "question": "Compare Random Forests and Gradient Boosted Trees (XGBoost/LightGBM) in terms of bias, variance, and hyperparameter tuning.",
                "category": "Algorithms",
                "expected_concepts": ["Bagging", "Boosting", "Bias Variance Tradeoff", "Learning Rate", "Regularization"],
            },
            {
                "question": "Explain L1 (Lasso) vs L2 (Ridge) regularization and how each impacts feature selection and collinearity.",
                "category": "Statistical Modeling",
                "expected_concepts": ["Sparsity", "Penalty Term", "Multicollinearity", "Shrinkage", "Feature Selection"],
            },
            {
                "question": "How would you design an A/B test to validate a new recommendation model in production?",
                "category": "Experimentation",
                "expected_concepts": ["Hypothesis Testing", "Sample Size", "Randomization", "P-Value", "Statistical Power"],
            },
            {
                "question": "Describe how you optimize slow analytical SQL queries and feature pipelines over millions of rows.",
                "category": "Data Engineering",
                "expected_concepts": ["Indexing", "Partitioning", "Query Plan", "Vectorization", "Caching"],
            },
            {
                "question": "How do you handle severe class imbalance (e.g., 0.5% positive rate) without hurting probability calibration?",
                "category": "Imbalanced Learning",
                "expected_concepts": ["Class Weights", "PR-AUC", "SMOTE", "Threshold Tuning", "Probability Calibration"],
            },
            {
                "question": "Explain the mechanics of gradient descent vs Adam optimizer and how learning rate schedules affect convergence.",
                "category": "Optimization",
                "expected_concepts": ["Momentum", "Adaptive Learning Rate", "Local Minima", "Step Size", "Convergence"],
            },
            {
                "question": "When would you use PCA vs UMAP vs feature importance for dimensionality reduction in tabular datasets?",
                "category": "Dimensionality Reduction",
                "expected_concepts": ["Variance Explained", "Linear Projection", "Non-Linear Manifold", "Interpretability", "Eigenvalues"],
            },
            {
                "question": "How do you detect and prevent target leakage when building customer churn features from historical event logs?",
                "category": "Feature Engineering",
                "expected_concepts": ["Point-in-Time Correctness", "Prediction Cutoff", "Future Information", "Validation"],
            },
            {
                "question": "Compare RMSE, MAE, and MAPE for regression forecasting, especially when outliers or zero targets exist.",
                "category": "Evaluation Metrics",
                "expected_concepts": ["Squared Error", "Absolute Error", "Outlier Sensitivity", "Scale Dependence", "Zero Division"],
            },
        ],
        "Hard": [
            {
                "question": "Design an end-to-end fraud detection ML pipeline on AWS handling 10M daily events with sub-100ms inference latency and drift monitoring.",
                "category": "ML System Design",
                "expected_concepts": ["Feature Store", "Data Drift", "Concept Drift", "Latency", "Model Registry", "Shadow Deployment"],
            },
            {
                "question": "How do you diagnose and fix covariate shift vs concept drift in a deployed scoring model without ground-truth labels arriving immediately?",
                "category": "Production ML",
                "expected_concepts": ["PSI", "KL Divergence", "Delayed Labels", "Retraining Trigger", "Monitoring"],
            },
            {
                "question": "Explain the mathematical intuition behind SHAP values and how they differ from permutation feature importance for correlated features.",
                "category": "Explainability",
                "expected_concepts": ["Shapley Values", "Game Theory", "Feature Attribution", "Collinearity", "Local Explainability"],
            },
            {
                "question": "How would you train and calibrate a ranking model under severe selection bias and cold-start items?",
                "category": "Ranking & RecSys",
                "expected_concepts": ["Propensity Score", "Calibration", "Cold Start", "NDCG", "Exploration Exploitation"],
            },
            {
                "question": "Walk through distributed model training and memory optimization strategies when datasets exceed single-node RAM.",
                "category": "Scalable ML",
                "expected_concepts": ["Data Parallelism", "Mini-Batch", "Out-of-Core", "Parquet", "Spark"],
            },
            {
                "question": "Design an uplift modeling and causal inference framework to target marketing incentives only to persuadable users.",
                "category": "Causal Inference",
                "expected_concepts": ["CATE", "Two-Model Approach", "T-Learner", "Qini Curve", "Treatment Effect"],
            },
            {
                "question": "How do you handle network interference (spillover effects) when running marketplace A/B experiments?",
                "category": "Advanced Experimentation",
                "expected_concepts": ["Cluster Randomization", "Switchback Design", "SUTVA", "Network Effects", "Variance"],
            },
            {
                "question": "Compare Bayesian optimization (TPE/Gaussian Processes) with Hyperband/ASHA for large-scale hyperparameter tuning.",
                "category": "AutoML & Tuning",
                "expected_concepts": ["Surrogate Model", "Acquisition Function", "Early Stopping", "Successive Halving", "Compute Budget"],
            },
            {
                "question": "How would you architect multi-armed bandits (Thompson Sampling / LinUCB) for real-time dynamic content ranking?",
                "category": "Contextual Bandits",
                "expected_concepts": ["Exploration Exploitation", "Regret", "Posterior Sampling", "Contextual Features", "Delayed Reward"],
            },
            {
                "question": "Explain how you verify fairness, disparate impact, and regulatory auditability for an automated credit or hiring scoring model.",
                "category": "Responsible AI",
                "expected_concepts": ["Equalized Odds", "Demographic Parity", "Proxy Variables", "Model Card", "Audit Trail"],
            },
        ],
    },
    "Backend Developer": {
        "Easy": [
            {
                "question": "Explain the key HTTP methods (GET, POST, PUT, PATCH, DELETE) and idempotency in RESTful API design.",
                "category": "API Design",
                "expected_concepts": ["Idempotency", "Status Codes", "PUT vs PATCH", "Stateless", "REST"],
            },
            {
                "question": "How do primary keys, foreign keys, and database indexes improve data integrity and read performance in PostgreSQL?",
                "category": "Databases",
                "expected_concepts": ["Foreign Key", "Referential Integrity", "B-Tree Index", "Query Speed", "Write Overhead"],
            },
            {
                "question": "What is JWT authentication, and how does password hashing with bcrypt protect stored credentials?",
                "category": "Security",
                "expected_concepts": ["Stateless Token", "Signature", "Salt", "One-Way Hash", "Expiration"],
            },
            {
                "question": "Explain synchronous vs asynchronous execution in FastAPI (def vs async def) and when blocking I/O hurts concurrency.",
                "category": "Concurrency",
                "expected_concepts": ["Event Loop", "Non-Blocking I/O", "Threadpool", "Coroutines", "Latency"],
            },
            {
                "question": "How do you structure validation and error handling cleanly across API endpoints using Pydantic?",
                "category": "Backend Architecture",
                "expected_concepts": ["Schema Validation", "HTTPException", "Status Codes", "Serialization", "Type Safety"],
            },
            {
                "question": "What is CORS, why do browsers enforce it, and how do you configure allowed origins safely in FastAPI?",
                "category": "Web Security",
                "expected_concepts": ["Same-Origin Policy", "Preflight OPTIONS", "Access-Control-Allow-Origin", "Credentials"],
            },
            {
                "question": "Compare offset-based pagination vs cursor-based (keyset) pagination for large database tables.",
                "category": "API Performance",
                "expected_concepts": ["OFFSET Cost", "Keyset Cursor", "Consistent Ordering", "Index Seek", "Scale"],
            },
            {
                "question": "Explain SQL injection and how parameterized queries prevent it in psycopg or SQLAlchemy.",
                "category": "Security",
                "expected_concepts": ["Prepared Statements", "Bind Parameters", "Input Escaping", "Untrusted Input"],
            },
            {
                "question": "What is the purpose of database connection pooling, and what happens if connections are not closed properly?",
                "category": "Databases",
                "expected_concepts": ["Connection Reuse", "Handshake Overhead", "Pool Exhaustion", "Context Manager"],
            },
            {
                "question": "Explain HTTP status codes 200, 201, 204, 400, 401, 403, 404, 409, and 422 with practical API examples.",
                "category": "API Design",
                "expected_concepts": ["401 vs 403", "409 Conflict", "422 Validation", "201 Created", "Client vs Server Errors"],
            },
        ],
        "Medium": [
            {
                "question": "How do you identify and eliminate N+1 query problems in a relational database-backed API?",
                "category": "Database Performance",
                "expected_concepts": ["JOIN", "Eager Loading", "Batch Query", "EXPLAIN ANALYZE", "Connection Pool"],
            },
            {
                "question": "Explain database transaction isolation levels and how you prevent race conditions during concurrent balance or inventory updates.",
                "category": "Transactions",
                "expected_concepts": ["ACID", "Row Locking", "SELECT FOR UPDATE", "Optimistic Locking", "Isolation Level"],
            },
            {
                "question": "Design a rate limiter using Redis for a multi-instance FastAPI service.",
                "category": "Distributed Systems",
                "expected_concepts": ["Token Bucket", "Sliding Window", "Atomic Increment", "TTL", "HTTP 429"],
            },
            {
                "question": "How do you design background task processing for heavy operations like PDF parsing and email notifications?",
                "category": "Async Architecture",
                "expected_concepts": ["Message Queue", "Worker", "Retries", "Dead Letter Queue", "Idempotent Consumer"],
            },
            {
                "question": "Explain strategies for zero-downtime database schema migrations in production.",
                "category": "Deployment",
                "expected_concepts": ["Expand Contract", "Backward Compatible", "Nullable Column", "Lock Timeout", "Rollback"],
            },
            {
                "question": "How do you design idempotency keys for payment or job-creation POST endpoints to safely handle client retries?",
                "category": "Reliability",
                "expected_concepts": ["Idempotency Key", "Unique Constraint", "Cached Response", "Payload Hash", "Retry Safety"],
            },
            {
                "question": "Compare RBAC (Role-Based Access Control) and ABAC (Attribute-Based Access Control) and how to enforce them in FastAPI dependencies.",
                "category": "Authorization",
                "expected_concepts": ["Dependencies", "Least Privilege", "Claims", "Ownership Check", "403 Forbidden"],
            },
            {
                "question": "How do you implement structured logging, correlation IDs, and health/readiness probes in a Python microservice?",
                "category": "Observability",
                "expected_concepts": ["Correlation ID", "JSON Logs", "Liveness vs Readiness", "Middleware", "Dependency Check"],
            },
            {
                "question": "Explain PostgreSQL indexing types (B-Tree, GIN, GiST, Partial Index) and when each is ideal.",
                "category": "Database Tuning",
                "expected_concepts": ["GIN JSONB", "Composite Index", "Partial Index", "Index Bloat", "EXPLAIN"],
            },
            {
                "question": "How do you securely handle large file uploads (PDF/DOCX) including size limits, MIME checks, and temporary storage cleanup?",
                "category": "File Handling",
                "expected_concepts": ["Streaming", "Size Limit 413", "Extension Validation", "Path Traversal", "Temp Cleanup"],
            },
        ],
        "Hard": [
            {
                "question": "Architect a multi-tenant SaaS backend handling 50k RPS with strict tenant isolation, connection pooling, and p99 latency under 50ms.",
                "category": "System Design",
                "expected_concepts": ["Connection Pooling", "Read Replicas", "Caching", "Tenant Isolation", "Sharding", "Observability"],
            },
            {
                "question": "Compare Saga orchestration vs choreography for maintaining eventual consistency across distributed microservices.",
                "category": "Distributed Transactions",
                "expected_concepts": ["Compensating Transaction", "Outbox Pattern", "Idempotency", "Eventual Consistency", "Message Broker"],
            },
            {
                "question": "How do you diagnose and resolve thread starvation, memory leaks, and tail-latency spikes in production Python APIs?",
                "category": "Performance Engineering",
                "expected_concepts": ["Profiling", "Tracing", "Garbage Collection", "Blocking Calls", "Circuit Breaker"],
            },
            {
                "question": "Design a secure OAuth2/JWT token rotation and immediate revocation strategy across distributed edge gateways.",
                "category": "Security Architecture",
                "expected_concepts": ["Refresh Token Rotation", "Short TTL", "Revocation List", "Redis", "Key Rotation"],
            },
            {
                "question": "How do you implement cache invalidation and stampede protection for hot keys in high-traffic APIs?",
                "category": "Caching",
                "expected_concepts": ["Cache Stampede", "Singleflight", "Write-Through", "Jittered TTL", "Fallback"],
            },
            {
                "question": "Design a webhook delivery engine supporting exponential backoff retries, HMAC signing, and per-tenant circuit breaking.",
                "category": "Event Systems",
                "expected_concepts": ["HMAC Signature", "Exponential Backoff", "Circuit Breaker", "Dead Letter Queue", "Replay Protection"],
            },
            {
                "question": "Explain the transactional outbox pattern with Debezium/CDC to guarantee atomic DB writes and Kafka event publishing.",
                "category": "Event-Driven Architecture",
                "expected_concepts": ["Outbox Table", "Change Data Capture", "At-Least-Once", "Consumer Deduplication", "Atomicity"],
            },
            {
                "question": "How would you design a distributed lock and leader election mechanism without introducing split-brain bugs?",
                "category": "Consensus & Coordination",
                "expected_concepts": ["Fencing Token", "Lease TTL", "Raft", "Clock Drift", "Compare-And-Set"],
            },
            {
                "question": "Walk through migrating a monolithic PostgreSQL database to read-replicas and partitioned tables without downtime.",
                "category": "Database Scaling",
                "expected_concepts": ["Replication Lag", "Read-Your-Writes", "Logical Replication", "Partition Key", "Cutover"],
            },
            {
                "question": "How do you protect backend APIs against BOLA/IDOR, SSRF, and timing attacks at scale?",
                "category": "Application Security",
                "expected_concepts": ["Object-Level Auth", "SSRF Allowlist", "Constant-Time Compare", "Rate Limiting", "Audit Logs"],
            },
        ],
    },
    "Cloud Engineer": {
        "Easy": [
            {
                "question": "Explain the core differences between IaaS, PaaS, and SaaS with cloud service examples.",
                "category": "Cloud Fundamentals",
                "expected_concepts": ["Shared Responsibility", "EC2", "Managed Services", "Abstraction", "Control"],
            },
            {
                "question": "What is a VPC, and how do public subnets, private subnets, and security groups isolate workloads?",
                "category": "Networking",
                "expected_concepts": ["CIDR", "NAT Gateway", "Route Table", "Security Group", "Firewall"],
            },
            {
                "question": "Explain IAM roles vs IAM users and the principle of least privilege.",
                "category": "Cloud Security",
                "expected_concepts": ["Least Privilege", "Temporary Credentials", "Policy", "AssumeRole", "Permissions"],
            },
            {
                "question": "How does object storage (e.g., S3) differ from block storage (EBS) in durability, cost, and access patterns?",
                "category": "Storage",
                "expected_concepts": ["Durability", "Object vs Block", "IOPS", "Lifecycle Policy", "HTTP Access"],
            },
            {
                "question": "What are the benefits of Infrastructure as Code (Terraform) compared to manual console provisioning?",
                "category": "IaC",
                "expected_concepts": ["Reproducibility", "Version Control", "Drift Detection", "State File", "Automation"],
            },
            {
                "question": "Compare vertical scaling vs horizontal scaling and when stateless services enable horizontal auto-scaling.",
                "category": "Scalability",
                "expected_concepts": ["Stateless", "Load Balancer", "Auto Scaling Group", "Scale Out", "Single Point of Failure"],
            },
            {
                "question": "How do DNS records (A, CNAME, ALIAS) and CDNs (CloudFront) reduce latency for global users?",
                "category": "Edge & DNS",
                "expected_concepts": ["Edge Caching", "TTL", "Anycast", "Origin Shield", "SSL Termination"],
            },
            {
                "question": "What is the difference between a Security Group and a Network ACL (NACL) in AWS?",
                "category": "Cloud Networking",
                "expected_concepts": ["Stateful", "Stateless", "Subnet Level", "Instance Level", "Deny Rules"],
            },
            {
                "question": "Explain encryption at rest vs encryption in transit using KMS and TLS certificates.",
                "category": "Cloud Security",
                "expected_concepts": ["KMS Keys", "TLS 1.3", "Envelope Encryption", "Certificate Rotation", "ACM"],
            },
            {
                "question": "How do Availability Zones differ from Cloud Regions, and why deploy databases across multiple AZs?",
                "category": "High Availability",
                "expected_concepts": ["Fault Isolation", "Synchronous Replication", "Failover", "Low Latency", "Region"],
            },
        ],
        "Medium": [
            {
                "question": "Design a highly available multi-AZ web architecture on AWS with auto-scaling, load balancing, and managed PostgreSQL.",
                "category": "Cloud Architecture",
                "expected_concepts": ["Application Load Balancer", "Multi-AZ", "Auto Scaling", "RDS Failover", "Health Checks"],
            },
            {
                "question": "How do you manage Terraform state safely across a team and prevent concurrent state corruption?",
                "category": "Infrastructure as Code",
                "expected_concepts": ["Remote Backend", "State Locking", "Workspaces", "Modules", "Drift"],
            },
            {
                "question": "Explain how VPC peering, Transit Gateway, and PrivateLink differ for cross-account service communication.",
                "category": "Cloud Networking",
                "expected_concepts": ["PrivateLink", "Transit Gateway", "Transitive Routing", "CIDR Overlap", "Private IP"],
            },
            {
                "question": "What strategies do you use to optimize cloud spend across compute, storage, and data transfer?",
                "category": "FinOps",
                "expected_concepts": ["Reserved Instances", "Spot Instances", "Right-Sizing", "Lifecycle Tiers", "Egress Cost"],
            },
            {
                "question": "How do you implement centralized logging, metrics, and alerting for distributed cloud microservices?",
                "category": "Observability",
                "expected_concepts": ["Structured Logs", "Distributed Tracing", "SLI SLO", "Alert Thresholds", "Retention"],
            },
            {
                "question": "Compare AWS ECS/Fargate, EKS, and Lambda for hosting containerized vs event-driven Python APIs.",
                "category": "Compute Platforms",
                "expected_concepts": ["Cold Start", "Control Plane", "Serverless Containers", "Cost Model", "Execution Limit"],
            },
            {
                "question": "How do you design secure cross-account IAM access and CI/CD OIDC federation without static access keys?",
                "category": "Identity & Access",
                "expected_concepts": ["OIDC Federation", "STS AssumeRole", "External ID", "Short-Lived Tokens", "Trust Policy"],
            },
            {
                "question": "Explain how VPC endpoints (Gateway vs Interface) eliminate NAT Gateway data transfer charges for S3 and ECR traffic.",
                "category": "Cost & Networking",
                "expected_concepts": ["Gateway Endpoint", "PrivateLink", "NAT Egress", "Route Table", "Security"],
            },
            {
                "question": "How do you test cloud backup restoration and verify RPO/RTO compliance before an actual outage occurs?",
                "category": "Reliability",
                "expected_concepts": ["GameDay", "Automated Restore", "Snapshot Verification", "RPO", "RTO"],
            },
            {
                "question": "Design a blue/green infrastructure cutover for stateful services using DNS weighted routing and read replicas.",
                "category": "Deployment Architecture",
                "expected_concepts": ["Weighted DNS", "Traffic Shifting", "Database Sync", "Rollback Plan", "TTL"],
            },
        ],
        "Hard": [
            {
                "question": "Design an active-active multi-region disaster recovery architecture with RPO < 1 minute and RTO < 5 minutes.",
                "category": "Disaster Recovery",
                "expected_concepts": ["RPO", "RTO", "Global DNS", "Cross-Region Replication", "Split Brain", "Failover"],
            },
            {
                "question": "Architect a zero-trust cloud network for regulated workloads with mTLS, private endpoints, and automated compliance checks.",
                "category": "Security Architecture",
                "expected_concepts": ["Zero Trust", "mTLS", "KMS Encryption", "Policy as Code", "Audit Trail"],
            },
            {
                "question": "How do you troubleshoot intermittent packet loss and DNS resolution latency in a hybrid cloud/on-prem VPN/Direct Connect link?",
                "category": "Network Diagnostics",
                "expected_concepts": ["MTU", "BGP", "Flow Logs", "Route Propagation", "DNS Caching"],
            },
            {
                "question": "Design a serverless event-driven ingestion pipeline handling bursty traffic without throttling downstream databases.",
                "category": "Serverless Scale",
                "expected_concepts": ["Backpressure", "SQS", "Dead Letter Queue", "Concurrency Limit", "Connection Proxy"],
            },
            {
                "question": "Explain Kubernetes cluster autoscaling (Cluster Autoscaler vs Karpenter) and pod disruption budgets during node upgrades.",
                "category": "Cloud Compute",
                "expected_concepts": ["Node Provisioning", "Bin Packing", "PodDisruptionBudget", "Graceful Drain", "Taints"],
            },
            {
                "question": "Design a multi-account AWS Landing Zone with Organizations, SCPs, centralized egress inspection, and guardrails.",
                "category": "Cloud Governance",
                "expected_concepts": ["Service Control Policies", "Account Isolation", "Inspection VPC", "Central Logging", "Guardrails"],
            },
            {
                "question": "How do you architect low-latency ML model inference on cloud GPUs with autoscaling and spot-instance fallback?",
                "category": "AI Infrastructure",
                "expected_concepts": ["Spot Fallback", "Warm Pool", "GPU Sharing", "Model Caching", "Queue Depth Scaling"],
            },
            {
                "question": "Walk through mitigating a large-scale DDoS and credential-stuffing attack using WAF, Shield, rate rules, and edge caching.",
                "category": "Edge Security",
                "expected_concepts": ["WAF Rate Limiting", "Layer 7 Mitigation", "Origin Cloaking", "Bot Control", "Cache Hit Ratio"],
            },
            {
                "question": "How do you implement immutable infrastructure and automated CIS benchmark remediation across thousands of cloud resources?",
                "category": "Compliance Automation",
                "expected_concepts": ["Packer Golden Image", "OPA Config", "Auto Remediation", "CIS Benchmark", "Drift"],
            },
            {
                "question": "Design a FinOps chargeback and anomaly-detection pipeline for shared Kubernetes clusters across 20 product teams.",
                "category": "Enterprise FinOps",
                "expected_concepts": ["Namespace Tagging", "Kubecost", "Idle Capacity", "Budget Alerts", "Unit Economics"],
            },
        ],
    },
    "AI Engineer": {
        "Easy": [
            {
                "question": "Explain what text embeddings are and why cosine similarity is used for semantic search.",
                "category": "Embeddings",
                "expected_concepts": ["Vector Space", "Cosine Similarity", "Semantic Meaning", "Normalized Vectors", "Dot Product"],
            },
            {
                "question": "What is Retrieval-Augmented Generation (RAG), and how does it reduce LLM hallucinations?",
                "category": "RAG Systems",
                "expected_concepts": ["Grounding", "Vector Database", "Context Window", "Retrieval", "Prompt Injection"],
            },
            {
                "question": "Explain temperature, top-p, and max_tokens in LLM text generation.",
                "category": "LLM Inference",
                "expected_concepts": ["Sampling", "Randomness", "Nucleus Sampling", "Determinism", "Token Limit"],
            },
            {
                "question": "Compare FAISS and ChromaDB for storing and querying dense embeddings.",
                "category": "Vector Stores",
                "expected_concepts": ["Approximate Nearest Neighbor", "Metadata Filtering", "In-Memory", "Persistence", "Index"],
            },
            {
                "question": "Why is chunk size and overlap important when indexing PDF documents for retrieval?",
                "category": "Document Processing",
                "expected_concepts": ["Chunk Overlap", "Context Preservation", "Token Budget", "Retrieval Precision", "Boundary"],
            },
            {
                "question": "Explain the role of system prompts, user prompts, and few-shot examples in guiding LLM behavior.",
                "category": "Prompt Engineering",
                "expected_concepts": ["System Instruction", "Few-Shot Learning", "In-Context Learning", "Output Format"],
            },
            {
                "question": "What is tokenization (BPE / WordPiece), and why do token limits affect both cost and latency?",
                "category": "Transformers",
                "expected_concepts": ["Subword Tokens", "Context Length", "Attention Complexity", "Token Pricing"],
            },
            {
                "question": "Compare bi-encoder sentence embeddings (like all-mpnet-base-v2) with cross-encoder models.",
                "category": "Semantic Search",
                "expected_concepts": ["Precomputed Vectors", "Inference Speed", "Pairwise Attention", "Accuracy vs Latency"],
            },
            {
                "question": "How do function calling / tool use APIs allow LLMs to interact reliably with external databases and APIs?",
                "category": "AI Agents",
                "expected_concepts": ["JSON Schema", "Tool Arguments", "Deterministic Execution", "Structured Output"],
            },
            {
                "question": "What are common failure modes when parsing resumes or PDFs for downstream AI matching?",
                "category": "Document AI",
                "expected_concepts": ["Multi-Column Layout", "Scanned OCR", "Synonym Mismatch", "Encoding Noise"],
            },
        ],
        "Medium": [
            {
                "question": "How do you evaluate a RAG pipeline systematically across retrieval quality and generation faithfulness?",
                "category": "AI Evaluation",
                "expected_concepts": ["Recall@K", "MRR", "Faithfulness", "Context Relevance", "Ground Truth Dataset"],
            },
            {
                "question": "Compare hybrid search (BM25 + dense bi-encoder) with cross-encoder reranking for production search.",
                "category": "Retrieval Architecture",
                "expected_concepts": ["Lexical Search", "Dense Embeddings", "RRF", "Cross-Encoder", "Latency Tradeoff"],
            },
            {
                "question": "When would you choose prompt engineering vs RAG vs LoRA fine-tuning for a domain-specific enterprise assistant?",
                "category": "LLM Adaptation",
                "expected_concepts": ["Knowledge Freshness", "Style Adaptation", "LoRA", "Cost", "Data Privacy"],
            },
            {
                "question": "How do you enforce structured JSON outputs, schema validation, and graceful fallbacks when calling LLM APIs?",
                "category": "AI Engineering",
                "expected_concepts": ["JSON Schema", "Pydantic", "Retries", "Fallback", "Deterministic Parsing"],
            },
            {
                "question": "Explain how you protect an enterprise LLM application against prompt injection and PII leakage.",
                "category": "AI Safety",
                "expected_concepts": ["Input Sanitization", "PII Redaction", "Guardrails", "Least Privilege Tools", "Output Filtering"],
            },
            {
                "question": "How do HNSW and IVF-PQ indexes work in FAISS, and what tradeoffs do they make on recall, memory, and query speed?",
                "category": "Vector Indexing",
                "expected_concepts": ["Graph Traversal", "Product Quantization", "Recall Tradeoff", "Memory Footprint"],
            },
            {
                "question": "Design a semantic caching layer using Redis or vector similarity to cut LLM API costs and latency.",
                "category": "LLM Optimization",
                "expected_concepts": ["Cosine Threshold", "Cache Hit Rate", "TTL", "False Positive Cache", "Latency"],
            },
            {
                "question": "How do you manage long-running multi-turn conversation memory without exceeding the model's context window?",
                "category": "Context Management",
                "expected_concepts": ["Rolling Summary", "Sliding Window", "Retrieval Memory", "Token Budgeting"],
            },
            {
                "question": "Explain how to build a skill-normalization and entity-extraction pipeline combining regex/dictionaries with embeddings.",
                "category": "NLP Pipelines",
                "expected_concepts": ["Synonym Dictionary", "Canonicalization", "Named Entity Recognition", "Precision Recall"],
            },
            {
                "question": "How do you implement streaming (SSE) responses and timeout/circuit-breaker fallbacks for external LLM providers?",
                "category": "AI Backend Reliability",
                "expected_concepts": ["Server-Sent Events", "Time to First Token", "Circuit Breaker", "Provider Fallback"],
            },
        ],
        "Hard": [
            {
                "question": "Design a multi-agent AI recruitment pipeline serving 10k concurrent users with embedding caching, streaming, and cost controls.",
                "category": "AI System Design",
                "expected_concepts": ["Semantic Cache", "Model Routing", "Token Budget", "Async Streaming", "Fallback Model"],
            },
            {
                "question": "Explain quantization (INT8/AWQ/GPTQ), KV-cache paging (vLLM), and continuous batching for high-throughput LLM serving.",
                "category": "LLM Inference Optimization",
                "expected_concepts": ["PagedAttention", "KV Cache", "Quantization", "Continuous Batching", "Throughput"],
            },
            {
                "question": "How do you build an automated CI/CD evaluation gate for LLM prompts and agent tools to prevent regressions?",
                "category": "LLMOps",
                "expected_concepts": ["Golden Dataset", "LLM-as-Judge", "Regression Threshold", "Latency SLA", "Tracing"],
            },
            {
                "question": "Design a fine-tuning and alignment pipeline (SFT + DPO) for domain-specific candidate-job matching embeddings.",
                "category": "Embedding & Alignment",
                "expected_concepts": ["Contrastive Loss", "Hard Negatives", "Bi-Encoder", "DPO", "Triplet Loss"],
            },
            {
                "question": "How do you architect tool-calling agents with idempotent actions, loop limits, and human-in-the-loop approvals?",
                "category": "Agentic Systems",
                "expected_concepts": ["Tool Schema", "Max Iterations", "Idempotency", "State Checkpoint", "Audit Log"],
            },
            {
                "question": "Design a multi-tenant RAG architecture with strict document-level RBAC filtering inside vector search.",
                "category": "Enterprise RAG Security",
                "expected_concepts": ["Pre-Filtering", "ACL Metadata", "Tenant Isolation", "No Data Leakage", "Audit"],
            },
            {
                "question": "Explain speculative decoding and FlashAttention and how each reduces memory bandwidth bottlenecks during transformer inference.",
                "category": "Transformer Internals",
                "expected_concepts": ["Draft Model", "IO-Aware Attention", "SRAM Tiling", "Memory Bandwidth", "Speedup"],
            },
            {
                "question": "How do you detect and mitigate bias, hallucinated citations, and calibration drift in automated AI interview evaluators?",
                "category": "AI Governance",
                "expected_concepts": ["Rubric Anchoring", "Bias Audit", "Deterministic Seed", "Human Review", "Score Calibration"],
            },
            {
                "question": "Architect a hybrid edge/cloud AI routing gateway that sends simple queries to small local models and complex tasks to GPT-4o.",
                "category": "Model Routing",
                "expected_concepts": ["Complexity Classifier", "Confidence Threshold", "Cost Savings", "SLA Routing", "Telemetry"],
            },
            {
                "question": "How do you handle incremental document updates, deletions, and re-embedding without downtime in a 50M-chunk vector index?",
                "category": "Large-Scale Retrieval",
                "expected_concepts": ["Upsert Versioning", "Tombstones", "Index Compaction", "Blue-Green Index", "Zero Downtime"],
            },
        ],
    },
    "Business Analyst": {
        "Easy": [
            {
                "question": "How do you gather ambiguous stakeholder requirements and convert them into clear user stories with acceptance criteria?",
                "category": "Requirements",
                "expected_concepts": ["Stakeholder Interviews", "User Stories", "Acceptance Criteria", "Scope", "Prioritization"],
            },
            {
                "question": "Explain the difference between leading and lagging KPIs with an example from recruitment or SaaS.",
                "category": "Metrics & KPIs",
                "expected_concepts": ["Leading Indicator", "Lagging Indicator", "Conversion Rate", "Time to Hire", "Actionable"],
            },
            {
                "question": "Write or explain a SQL query using GROUP BY and HAVING to find job roles with more than 10 applicants.",
                "category": "SQL Analysis",
                "expected_concepts": ["GROUP BY", "COUNT", "HAVING", "WHERE vs HAVING", "Aggregation"],
            },
            {
                "question": "How do you choose the right chart type (bar, line, funnel, scatter) when building an executive dashboard in Power BI or Tableau?",
                "category": "Data Visualization",
                "expected_concepts": ["Time Series", "Funnel Conversion", "Comparison", "Clarity", "Audience"],
            },
            {
                "question": "What is UAT (User Acceptance Testing), and what role does a Business Analyst play during release sign-off?",
                "category": "Delivery",
                "expected_concepts": ["Test Scenarios", "Acceptance Criteria", "Defect Triage", "Sign-Off", "Business Rules"],
            },
            {
                "question": "Explain the difference between functional and non-functional requirements with examples for an ATS platform.",
                "category": "Requirements Engineering",
                "expected_concepts": ["Functional Behavior", "Latency Security Scalability", "SLA", "Compliance"],
            },
            {
                "question": "How do INNER JOIN and LEFT JOIN behave differently in SQL when combining candidates and resume tables?",
                "category": "SQL Analysis",
                "expected_concepts": ["INNER JOIN", "LEFT JOIN", "NULL Handling", "Unmatched Rows", "Foreign Key"],
            },
            {
                "question": "What is a SWOT or Gap Analysis, and when do you use it at the start of an initiative?",
                "category": "Business Strategy",
                "expected_concepts": ["Current State", "Future State", "Strengths Weaknesses", "Action Plan"],
            },
            {
                "question": "How do you handle scope creep from stakeholders midway through an agile sprint?",
                "category": "Agile Delivery",
                "expected_concepts": ["Backlog", "Impact Assessment", "Product Owner", "Tradeoffs", "Next Sprint"],
            },
            {
                "question": "Explain mean vs median vs percentiles when reporting time-to-hire across departments.",
                "category": "Descriptive Statistics",
                "expected_concepts": ["Skewed Distribution", "Outliers", "Median", "P90", "Representative Metric"],
            },
        ],
        "Medium": [
            {
                "question": "Walk through how you diagnose a sudden 20% drop in candidate application completion rate using funnel and cohort analysis.",
                "category": "Product Analytics",
                "expected_concepts": ["Funnel Drop-off", "Cohort Analysis", "Segmentation", "Root Cause", "Hypothesis"],
            },
            {
                "question": "Compare MoSCoW, RICE, and Kano prioritization frameworks when balancing competing engineering and HR requests.",
                "category": "Prioritization",
                "expected_concepts": ["Reach Impact Confidence Effort", "Tradeoffs", "Stakeholder Alignment", "ROI", "Dependencies"],
            },
            {
                "question": "How do you model current-state (As-Is) vs future-state (To-Be) workflows using BPMN or process flowcharts?",
                "category": "Process Modeling",
                "expected_concepts": ["Bottlenecks", "Swimlanes", "Gap Analysis", "Automation Opportunity", "Handoffs"],
            },
            {
                "question": "Explain how you validate data quality and reconcile discrepancies between an ATS database and BI dashboards.",
                "category": "Data Governance",
                "expected_concepts": ["Source of Truth", "Duplicate Records", "Null Checks", "ETL Validation", "Reconciliation"],
            },
            {
                "question": "How do you quantify the business ROI of introducing an AI resume-screening & skill-gap workflow?",
                "category": "Business Case",
                "expected_concepts": ["Hours Saved", "Time to Fill", "Quality of Hire", "Cost Reduction", "Baseline Comparison"],
            },
            {
                "question": "Design a star-schema data mart (fact and dimension tables) for recruitment pipeline reporting.",
                "category": "Data Modeling",
                "expected_concepts": ["Fact Table", "Dimension Tables", "Grain", "Slowly Changing Dimensions", "Query Speed"],
            },
            {
                "question": "How do you conduct a RACI matrix alignment workshop across HR, Legal, Security, and Engineering?",
                "category": "Stakeholder Management",
                "expected_concepts": ["Responsible Accountable", "Consulted Informed", "Decision Ownership", "Governance"],
            },
            {
                "question": "Explain how you write edge-case acceptance criteria using Given-When-Then (Gherkin) for RBAC and role permissions.",
                "category": "Requirements Specification",
                "expected_concepts": ["Given When Then", "Negative Cases", "403 Unauthorized", "Boundary Conditions"],
            },
            {
                "question": "How do you measure retention and post-hire performance to validate whether interview scorecards predict success?",
                "category": "Talent Analytics",
                "expected_concepts": ["Predictive Validity", "90-Day Retention", "Calibration", "False Positives", "Feedback Loop"],
            },
            {
                "question": "Describe how you facilitate trade-off discussions when data shows a widely requested feature has low projected adoption.",
                "category": "Product Discovery",
                "expected_concepts": ["Evidence-Based", "Opportunity Cost", "MVP Experiment", "Stakeholder Empathy"],
            },
        ],
        "Hard": [
            {
                "question": "Design an executive analytics framework and KPI tree connecting recruiter efficiency, candidate experience, and hiring quality.",
                "category": "Strategic Analytics",
                "expected_concepts": ["Metric Tree", "North Star Metric", "Guardrail Metrics", "Retention", "Bias Monitoring"],
            },
            {
                "question": "How do you design an experimentation & causal inference plan when true A/B randomization is not possible across enterprise clients?",
                "category": "Causal Analysis",
                "expected_concepts": ["Difference in Differences", "Propensity Matching", "Confounders", "Selection Bias", "Baseline"],
            },
            {
                "question": "Lead a cross-functional discovery for migrating from legacy spreadsheets to an integrated multi-ATS platform with zero data loss.",
                "category": "Enterprise Transformation",
                "expected_concepts": ["Data Mapping", "Change Management", "Risk Mitigation", "Migration Validation", "Training"],
            },
            {
                "question": "How do you detect and mitigate potential fairness or demographic bias in automated scoring KPIs?",
                "category": "Governance & Ethics",
                "expected_concepts": ["Adverse Impact", "Disparate Impact", "Auditability", "Proxy Features", "Compliance"],
            },
            {
                "question": "Describe how you handle conflicting executive priorities during a strict regulatory deadline without sacrificing core product quality.",
                "category": "Stakeholder Leadership",
                "expected_concepts": ["Scope Negotiation", "MVP", "Risk Register", "Escalation", "Tradeoff Matrix"],
            },
            {
                "question": "Build a multi-year SaaS capacity and unit-economics forecast factoring in AI inference costs, seat growth, and churn.",
                "category": "Financial Modeling",
                "expected_concepts": ["Gross Margin", "LTV CAC", "Cohort Retention", "Sensitivity Analysis", "Unit Cost"],
            },
            {
                "question": "How do you govern enterprise master data definitions (e.g., 'Active Candidate', 'Time to Fill') across regional HR teams?",
                "category": "Enterprise Data Governance",
                "expected_concepts": ["Semantic Layer", "Data Dictionary", "Stewardship", "Single Definition", "Lineage"],
            },
            {
                "question": "Design an audit and compliance workflow for GDPR / candidate data deletion requests across integrated ATS and analytics stores.",
                "category": "Privacy & Compliance",
                "expected_concepts": ["Right to Erasure", "Cascade Deletion", "Audit Trail", "Retention Policy", "PII Mapping"],
            },
            {
                "question": "How do you rescue a stalled enterprise analytics rollout suffering from low recruiter adoption and distrust in AI scores?",
                "category": "Change Management",
                "expected_concepts": ["Explainability", "Shadow Mode", "Champions", "Training", "Trust Calibration"],
            },
            {
                "question": "Evaluate build-vs-buy tradeoffs for integrating external ATS connectors vs building custom enterprise webhooks.",
                "category": "Strategic Architecture",
                "expected_concepts": ["Total Cost of Ownership", "Time to Market", "Maintenance Burden", "Vendor Lock-in", "SLA"],
            },
        ],
    },
    "DevOps Engineer": {
        "Easy": [
            {
                "question": "Explain the difference between a Docker image and a Docker container, and how multi-stage Dockerfiles reduce image size.",
                "category": "Containers",
                "expected_concepts": ["Layers", "Immutable Image", "Multi-Stage Build", "Base Image", "Runtime"],
            },
            {
                "question": "What are the key stages of a CI/CD pipeline (build, test, lint, scan, deploy), and why should builds be reproducible?",
                "category": "CI/CD",
                "expected_concepts": ["Automated Tests", "Artifact", "Pinning Versions", "Fast Feedback", "Deployment"],
            },
            {
                "question": "Explain the core Kubernetes objects: Pod, Deployment, Service, and ConfigMap/Secret.",
                "category": "Kubernetes",
                "expected_concepts": ["ReplicaSet", "Load Balancing", "Declarative", "Environment Config", "Self-Healing"],
            },
            {
                "question": "How do you securely store and inject API keys and database credentials in CI/CD pipelines without committing `.env` files?",
                "category": "DevSecOps",
                "expected_concepts": ["Secrets Manager", "Environment Variables", "Gitignore", "Least Privilege", "Rotation"],
            },
            {
                "question": "What basic Linux commands and metrics do you check first when an API container becomes unresponsive?",
                "category": "Linux & Troubleshooting",
                "expected_concepts": ["CPU Memory", "Logs", "Ports", "OOMKilled", "Disk Space"],
            },
            {
                "question": "Explain how a reverse proxy (like Nginx or Caddy) handles TLS termination, compression, and upstream load balancing.",
                "category": "Web Infrastructure",
                "expected_concepts": ["Reverse Proxy", "TLS Termination", "Health Check", "Upstream", "Keep-Alive"],
            },
            {
                "question": "What is the difference between Git merge, rebase, and squash-merge in team CI workflows?",
                "category": "Source Control",
                "expected_concepts": ["Commit History", "Linear History", "Conflict Resolution", "Pull Request"],
            },
            {
                "question": "Why should containers run as a non-root user, and how do resource requests vs limits prevent noisy-neighbor issues?",
                "category": "Container Security",
                "expected_concepts": ["Non-Root UID", "CPU Throttling", "Memory Limit", "OOMKill", "Isolation"],
            },
            {
                "question": "Explain the difference between vertical pod scaling, horizontal pod autoscaling (HPA), and cluster autoscaling.",
                "category": "Kubernetes Scaling",
                "expected_concepts": ["HPA", "CPU Target", "Pod Replicas", "Node Capacity", "Metrics Server"],
            },
            {
                "question": "What is the difference between an SLI, an SLO, and an SLA?",
                "category": "SRE Fundamentals",
                "expected_concepts": ["Indicator", "Objective", "Agreement", "Error Budget", "Reliability"],
            },
        ],
        "Medium": [
            {
                "question": "Compare Rolling, Blue-Green, and Canary deployments in Kubernetes, including automated rollback triggers.",
                "category": "Deployment Strategies",
                "expected_concepts": ["Zero Downtime", "Traffic Shifting", "Error Rate", "Readiness Probe", "Rollback"],
            },
            {
                "question": "How do liveness, readiness, and startup probes differ in Kubernetes, and what goes wrong if readiness probes hit an external database?",
                "category": "Reliability",
                "expected_concepts": ["Cascading Failure", "Traffic Routing", "Restart Loop", "Graceful Shutdown", "SIGTERM"],
            },
            {
                "question": "Design a GitHub Actions CI/CD workflow with dependency caching, container vulnerability scanning, and environment approvals.",
                "category": "CI/CD Automation",
                "expected_concepts": ["SAST", "Image Scan", "OIDC", "Caching", "Manual Approval"],
            },
            {
                "question": "Explain the Three Pillars of Observability (Logs, Metrics, Traces) using Prometheus, Grafana, and OpenTelemetry.",
                "category": "Observability",
                "expected_concepts": ["Cardinality", "Correlation ID", "RED Metrics", "Golden Signals", "Alert Fatigue"],
            },
            {
                "question": "How do you manage secrets, TLS certificates, and RBAC across staging and production Kubernetes namespaces?",
                "category": "Platform Security",
                "expected_concepts": ["RBAC", "NetworkPolicy", "Cert-Manager", "External Secrets", "Namespace Isolation"],
            },
            {
                "question": "How do you handle graceful shutdown (SIGTERM draining) in Uvicorn/FastAPI pods during Kubernetes rolling updates?",
                "category": "Zero-Downtime Ops",
                "expected_concepts": ["SIGTERM", "preStop Hook", "In-Flight Requests", "terminationGracePeriodSeconds", "Endpoint Removal"],
            },
            {
                "question": "Compare Helm, Kustomize, and Terraform for managing multi-environment Kubernetes manifests.",
                "category": "Config Management",
                "expected_concepts": ["Templating", "Overlays", "Dry Run", "Drift", "Environment Parity"],
            },
            {
                "question": "How do you design log rotation, structured JSON logging, and PII scrubbing in containerized production workloads?",
                "category": "Logging Pipelines",
                "expected_concepts": ["FluentBit", "JSON Schema", "PII Redaction", "Log Retention", "Disk Saturation"],
            },
            {
                "question": "Explain Kubernetes NetworkPolicies and how you enforce default-deny ingress/egress between microservices.",
                "category": "Kubernetes Networking",
                "expected_concepts": ["Default Deny", "Pod Selector", "Namespace Selector", "DNS Egress", "CNI"],
            },
            {
                "question": "How do you test disaster recovery, chaos engineering experiments, and automated database failover in staging?",
                "category": "Chaos & Resilience",
                "expected_concepts": ["Fault Injection", "Blast Radius", "GameDay", "Failover Time", "Runbook"],
            },
        ],
        "Hard": [
            {
                "question": "Architect a multi-region GitOps platform using ArgoCD, Terraform, and progressive delivery with automated SLO burn-rate alerts.",
                "category": "Platform Engineering",
                "expected_concepts": ["GitOps", "Error Budget", "Burn Rate", "Drift Reconciliation", "Progressive Delivery"],
            },
            {
                "question": "Walk through a post-mortem and remediation plan for a cascading microservice outage caused by retry storms and connection pool exhaustion.",
                "category": "Incident Response",
                "expected_concepts": ["Exponential Backoff", "Jitter", "Circuit Breaker", "Bulkhead", "Blameless Postmortem"],
            },
            {
                "question": "How do you harden container supply chains (SBOM, image signing, admission controllers) for SOC2/enterprise compliance?",
                "category": "Supply Chain Security",
                "expected_concepts": ["SBOM", "Cosign", "OPA Gatekeeper", "Distroless", "Non-Root"],
            },
            {
                "question": "Design high-throughput observability ingestion without blowing up Prometheus cardinality or logging storage costs.",
                "category": "Observability at Scale",
                "expected_concepts": ["Label Cardinality", "Tail Sampling", "Recording Rules", "Log Aggregation", "Retention Tiering"],
            },
            {
                "question": "Explain eBPF-based networking/observability and when you would adopt a service mesh vs lightweight ingress.",
                "category": "Advanced Infrastructure",
                "expected_concepts": ["eBPF", "Service Mesh", "Sidecar Overhead", "mTLS", "Control Plane"],
            },
            {
                "question": "How do you debug kernel-level cgroup CPU throttling, conntrack table exhaustion, and DNS conntrack races in high-RPS clusters?",
                "category": "Linux & K8s Internals",
                "expected_concepts": ["CFS Quota", "Conntrack", "NodeLocal DNSCache", "UDP Race", "Sysctl"],
            },
            {
                "question": "Design an internal developer platform (IDP) enabling 50 squads to self-service compliant environments with golden paths.",
                "category": "Developer Experience",
                "expected_concepts": ["Golden Path", "Self-Service", "Guardrails", "Service Catalog", "Ephemeral Envs"],
            },
            {
                "question": "Architect zero-downtime Kubernetes control-plane and CNI upgrades across production clusters hosting stateful workloads.",
                "category": "Cluster Lifecycle",
                "expected_concepts": ["Blue-Green Cluster", "PDB", "Drain Strategy", "etcd Backup", "Weighted Cutover"],
            },
            {
                "question": "How do you automate secret rotation for PostgreSQL credentials and TLS root CAs across running workloads without restarts?",
                "category": "Zero-Downtime Security",
                "expected_concepts": ["Dynamic Secrets", "Vault Agent", "Dual-Valid Window", "Hot Reload", "Short TTL"],
            },
            {
                "question": "Design an automated capacity planning and load-testing framework that validates p99 latency and autoscaling before major launches.",
                "category": "Performance Reliability",
                "expected_concepts": ["k6 Load Test", "Autoscaling Lag", "Saturation Point", "Bottleneck Analysis", "SLO Gate"],
            },
        ],
    },
}


def clamp_question_count(count: Any, default: int = 5) -> int:
    """Strictly clamp question count into [1, 10]."""
    try:
        val = int(count)
    except (TypeError, ValueError):
        val = default
    return max(MIN_QUESTIONS, min(MAX_QUESTIONS, val))


def _resolve_role(role: str) -> str:
    clean = (role or "").strip()
    if not clean:
        return "Data Scientist"
    for canonical in SUPPORTED_ROLES:
        if canonical.lower() == clean.lower():
            return canonical
    low = clean.lower()
    if "data" in low and "scien" in low:
        return "Data Scientist"
    if re.search(r"\bbackend\b", low):
        return "Backend Developer"
    if re.search(r"\bcloud\b", low):
        return "Cloud Engineer"
    if re.search(r"\b(ai|llm|ml)\b", low):
        return "AI Engineer"
    if re.search(r"\bbusiness\s+analyst\b", low):
        return "Business Analyst"
    if re.search(r"\bdevops\b", low) or re.search(r"\bsre\b", low):
        return "DevOps Engineer"
    return clean


def _normalize_difficulty(difficulty: str | None) -> str:
    d = (difficulty or "Medium").strip().capitalize()
    return d if d in VALID_DIFFICULTIES else "Medium"


def _gpt4o_generate(
    role: str,
    difficulty: str,
    skills: list[str],
    count: int,
    question_type: str = "open_ended",
) -> list[dict[str, Any]] | None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None

    skill_hint = f" Focus especially on these skills: {', '.join(skills)}." if skills else ""
    if question_type == "mcq":
        format_instr = (
            "Each item MUST be a multiple-choice question with keys: "
            "'id' (1-based int), 'question_type': 'mcq', 'question' (string), 'category' (short string), "
            "'options' (object with keys 'A', 'B', 'C', 'D'), 'correct_option' ('A'|'B'|'C'|'D'), "
            "'explanation' (1 concise sentence), 'expected_concepts' (list of 2-4 concise tags)."
        )
    elif question_type == "mixed":
        format_instr = (
            "Include roughly half 'mcq' items (with 'options' A-D, 'correct_option', 'explanation') "
            "and half 'open_ended' items (with 'expected_concepts' list of 3-5 concept strings). "
            "Include 'question_type' ('mcq' or 'open_ended') on every item."
        )
    else:
        format_instr = (
            "Each item must have keys: 'id' (1-based int), 'question' (string), 'category' (short string), "
            "'expected_concepts' (list of 3-5 concise concept strings)."
        )

    prompt = (
        f"Generate exactly {count} {difficulty}-level technical interview questions for a {role} candidate.{skill_hint} "
        f"Return strict JSON with key 'questions' containing a list of objects. {format_instr}"
    )
    payload = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4o"),
        "temperature": 0.4,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You are an expert technical interviewer. Output valid JSON only."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        raw_qs = parsed.get("questions") or []
        if not isinstance(raw_qs, list) or not raw_qs:
            return None
        formatted: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_qs[:count], start=1):
            cat = str(item.get("category") or "Technical").strip()
            q_kind = normalize_question_type(item.get("question_type") or ("mcq" if item.get("options") else question_type))
            entry: dict[str, Any] = {
                "id": idx,
                "question_type": "mcq" if q_kind == "mcq" else "open_ended",
                "question": str(item.get("question") or "").strip(),
                "role": role,
                "difficulty": difficulty,
                "category": cat,
                "topic": cat,
                "expected_concepts": [str(c).strip() for c in (item.get("expected_concepts") or []) if str(c).strip()][:6],
            }
            if entry["question_type"] == "mcq":
                raw_opts = item.get("options") or {}
                opts = {k: str(raw_opts.get(k) or "").strip() for k in ("A", "B", "C", "D")}
                corr = str(item.get("correct_option") or "A").strip().upper()
                if not all(opts.values()) or corr not in ("A", "B", "C", "D"):
                    continue
                entry["options"] = opts
                entry["correct_option"] = corr
                entry["explanation"] = str(item.get("explanation") or "").strip()
            formatted.append(entry)
        valid = [q for q in formatted if q["question"]]
        return valid if len(valid) >= count else None
    except Exception as exc:
        logger.warning("GPT-4o question generation fallback triggered: %s", exc)
        return None


def _custom_role_questions(role: str, difficulty: str, skills: list[str], count: int) -> list[dict[str, Any]]:
    base_skills = skills if skills else ["System Design", "Problem Solving", "Testing", "Security", "Scalability"]
    primary = base_skills[0]
    secondary = base_skills[1] if len(base_skills) > 1 else "Architecture"
    templates = [
        ("Core Architecture", f"Walk through the end-to-end architecture you would design as a {role} using {primary}.", [primary, "Scalability", "Reliability", "Tradeoffs"]),
        ("Debugging & Root Cause", f"Describe a complex production issue you diagnosed in a {role} workflow and how you prevented recurrence.", ["Root Cause Analysis", "Monitoring", "Logs", "Mitigation"]),
        ("Quality & Testing", f"How do you ensure deliverable quality, automated testing, and maintainability in a {role} project?", ["Automated Testing", "Code Review", "Documentation", "CI/CD"]),
        ("Data & Performance", f"What metrics and optimizations do you prioritize when scaling {role} deliverables under peak load?", ["Latency", "Throughput", "Bottlenecks", "Caching"]),
        ("Stakeholder Alignment", f"How do you align technical tradeoffs with product and business stakeholders as a {role}?", ["Requirements", "Prioritization", "Communication", "Risk Management"]),
        ("Security & Compliance", f"What security controls, access boundaries, and audit practices do you enforce in {role} systems?", ["Least Privilege", "Validation", "Encryption", "Audit Logs"]),
        ("Integration & APIs", f"How do you design resilient integrations between {secondary} components and external services with retries and timeouts?", ["Timeouts", "Idempotency", "Retries", "Error Handling"]),
        ("Observability & SLAs", f"Which SLIs, SLOs, and alerting thresholds would you establish to monitor {role} health in production?", ["SLI", "SLO", "Alerting", "Dashboards"]),
        ("Data Modeling & State", f"Explain how you structure persistent data models and handle schema evolution safely for {role} workloads.", ["Schema Design", "Indexing", "Migrations", "Data Integrity"]),
        ("Continuous Improvement", f"Tell us about a major bottleneck or technical debt item you refactored as a {role}, and how you measured impact.", ["Refactoring", "Baseline Metrics", "Impact", "Tradeoffs"]),
    ]
    out: list[dict[str, Any]] = []
    for idx in range(count):
        cat, q_text, concepts = templates[idx]
        out.append({
            "id": idx + 1,
            "question": q_text,
            "role": role,
            "difficulty": difficulty,
            "category": cat,
            "topic": cat,
            "expected_concepts": concepts,
        })
    return out


def _generate_open_ended_fallback(
    resolved_role: str,
    norm_diff: str,
    norm_skills: list[str],
    safe_count: int,
) -> list[dict[str, Any]]:
    role_bank = _QUESTION_BANK.get(resolved_role)
    if role_bank:
        pool: list[dict[str, Any]] = list(role_bank.get(norm_diff) or role_bank["Medium"])
        seen_q = {item["question"] for item in pool}

        if len(pool) < safe_count:
            for alt_diff in VALID_DIFFICULTIES:
                for item in role_bank.get(alt_diff, []):
                    if item["question"] not in seen_q:
                        seen_q.add(item["question"])
                        pool.append(item)
                        if len(pool) >= safe_count:
                            break
                if len(pool) >= safe_count:
                    break

        selected = pool[:safe_count]
        return [
            {
                "id": idx,
                "question_type": "open_ended",
                "question": item["question"],
                "role": resolved_role,
                "difficulty": norm_diff,
                "category": item["category"],
                "topic": item["category"],
                "expected_concepts": list(item["expected_concepts"]),
            }
            for idx, item in enumerate(selected, start=1)
        ]

    questions = _custom_role_questions(resolved_role, norm_diff, norm_skills, safe_count)
    for q in questions:
        q["question_type"] = "open_ended"
    return questions


def generate_questions(
    role: str,
    difficulty: str = "Medium",
    skills: list[str] | None = None,
    count: int = 5,
    question_type: str = "open_ended",
    level: str | None = None,
) -> dict[str, Any]:
    """Generate 1 to 10 unique role- and difficulty-specific open-ended, MCQ, or mixed questions."""
    resolved_role = _resolve_role(role)
    norm_diff = _normalize_difficulty(level if level is not None else difficulty)
    norm_skills = normalize_skills(skills or [])
    safe_count = clamp_question_count(count)
    norm_type = normalize_question_type(question_type)

    gpt_qs = _gpt4o_generate(resolved_role, norm_diff, norm_skills, safe_count, question_type=norm_type)
    if gpt_qs:
        return {
            "role": resolved_role,
            "difficulty": norm_diff,
            "question_type": norm_type,
            "count": len(gpt_qs),
            "engine": "gpt-4o",
            "questions": gpt_qs,
        }

    if norm_type == "mcq":
        questions = get_mcq_questions(resolved_role, norm_diff, norm_skills, safe_count)
    elif norm_type == "mixed":
        mcq_cnt = (safe_count + 1) // 2
        open_cnt = safe_count - mcq_cnt
        mcqs = get_mcq_questions(resolved_role, norm_diff, norm_skills, mcq_cnt)
        opens = _generate_open_ended_fallback(resolved_role, norm_diff, norm_skills, max(open_cnt, 1))[:open_cnt]
        mixed: list[dict[str, Any]] = []
        for idx in range(max(len(mcqs), len(opens))):
            if idx < len(mcqs):
                mixed.append(mcqs[idx])
            if idx < len(opens):
                mixed.append(opens[idx])
        questions = []
        for pos, item in enumerate(mixed[:safe_count], start=1):
            copy_item = dict(item)
            copy_item["id"] = pos
            questions.append(copy_item)
    else:
        questions = _generate_open_ended_fallback(resolved_role, norm_diff, norm_skills, safe_count)

    return {
        "role": resolved_role,
        "difficulty": norm_diff,
        "question_type": norm_type,
        "count": len(questions),
        "engine": "builtin-rubric-fallback",
        "questions": questions,
    }
