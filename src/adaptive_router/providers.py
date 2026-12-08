"""The cloud providers Atlas answers about, and everything provider-specific in one place: how each is named in a question, its services,
the code identifiers only it has, and where its documentation lives. Adding a provider is adding one entry here plus a docs client in docs.py.

`detect()` turns text into evidence per provider (a score and the reasons for it). It is deterministic, makes no model call and never raises.
The smart router (router.py) decides what to do with that evidence."""
import re
from dataclasses import dataclass

PROVIDERS_VERSION = "providers-2"  # part of the answer-cache identity: bump when detection rules or the per-cloud search text change

_I = re.IGNORECASE


@dataclass(frozen=True)
class Provider:
    id: str
    name: str  # "Amazon Web Services"
    short: str  # "AWS"
    docs_source: str  # the `source` label on its citations
    docs_label: str  # "AWS documentation"
    names: re.Pattern  # explicit mentions: strong evidence
    symbols: re.Pattern | None  # code identifiers only this provider has: strong evidence
    hosts: tuple[str, ...]  # documentation links must be https and on one of these hosts (or a subdomain)
    sdk_index: bool  # whether Atlas has an installed-SDK reference index for it (only Azure does)
    weak: re.Pattern | None = None  # a hint that is not enough alone ("google" could be anything Google)


PROVIDERS: dict[str, Provider] = {
    "azure": Provider(
        "azure", "Microsoft Azure", "Azure", "microsoft-learn", "Microsoft Learn",
        names=re.compile(r"\bazure\b|\bmicrosoft(?: learn)?\b|\bms learn\b", _I),
        symbols=re.compile(
            r"\bazure[.\-_]\w+|\bDefaultAzureCredential\b|\b(?:Blob|Container|Queue|Table|File|DataLake|Share|Cosmos|ServiceBus|KeyVault|Secret|Key|Certificate)\w*Client\b"
            r"|\b\w*_blob\w*\b|\b(?:ResourceExistsError|ResourceNotFoundError|HttpResponseError|ClientAuthenticationError)\b"),
        hosts=("learn.microsoft.com",), sdk_index=True),
    "aws": Provider(
        "aws", "Amazon Web Services", "AWS", "aws-docs", "AWS documentation",
        names=re.compile(r"\baws\b|\bamazon web services\b|\bamazon\b", _I),
        symbols=re.compile(r"\bboto3\b|\bbotocore\b|\bawscli\b", _I),
        hosts=("docs.aws.amazon.com", "aws.amazon.com", "repost.aws", "boto3.amazonaws.com"), sdk_index=False),
    "gcp": Provider(
        "gcp", "Google Cloud", "Google Cloud", "google-cloud-docs", "Google Cloud documentation",
        names=re.compile(r"\bgcp\b|\bgoogle cloud(?: platform)?\b", _I),
        symbols=re.compile(r"\bgcloud\b|\bgsutil\b|\bgoogle[.\-_]cloud\b", _I),
        weak=re.compile(r"\bgoogle\b", _I),
        hosts=("cloud.google.com", "docs.cloud.google.com", "firebase.google.com", "ai.google.dev", "developers.google.com"), sdk_index=False),
}

# (pattern, canonical name, provider id or None). A specific service is listed before a generic one and consumes its words, so
# "Azure AI Search" is not also "Azure AI". Provider-neutral concepts have provider None: they shape the search but never pick a cloud.
SERVICES: list[tuple[str, str, str | None]] = [
    # --- Azure
    (r"azure openai|open ai service", "Azure OpenAI", "azure"),
    (r"azure ai search|cognitive search|azure search", "Azure AI Search", "azure"),
    (r"azure ai foundry|ai foundry|foundry|azure ai services?|azure ai|cognitive services?|azure cognitive", "Azure AI", "azure"),
    (r"azure machine learning|azure ml|\bAML\b", "Azure Machine Learning", "azure"),
    (r"blob storage|blob container|\bblobs?\b|azure storage|storage account|adls|data lake", "Azure Blob Storage", "azure"),
    (r"managed identit(?:y|ies)|\bmsi\b", "Managed identities", "azure"),
    (r"key ?vault", "Azure Key Vault", "azure"),
    (r"cosmos ?db", "Azure Cosmos DB", "azure"),
    (r"azure functions?", "Azure Functions", "azure"),
    (r"\baks\b|azure kubernetes", "Azure Kubernetes Service", "azure"),
    (r"app service|azure web apps?", "Azure App Service", "azure"),
    (r"service bus", "Azure Service Bus", "azure"),
    (r"event hubs?", "Azure Event Hubs", "azure"),
    (r"event grid", "Azure Event Grid", "azure"),
    (r"azure virtual machines?|azure vms?", "Azure Virtual Machines", "azure"),
    (r"container apps?", "Azure Container Apps", "azure"),
    (r"synapse", "Azure Synapse Analytics", "azure"),
    (r"logic apps?", "Azure Logic Apps", "azure"),
    (r"azure dns", "Azure DNS", "azure"),
    (r"front door|azure cdn", "Azure Front Door", "azure"),
    # --- AWS (additions used by the comparator)
    (r"redshift", "Amazon Redshift", "aws"),
    (r"aws iam", "AWS IAM", "aws"),
    (r"azure devops|azure pipelines", "Azure DevOps", "azure"),
    (r"entra|active directory|\baad\b|azure ad", "Microsoft Entra ID", "azure"),
    (r"azure sql|azure sql database", "Azure SQL Database", "azure"),
    (r"azure monitor|application insights|log analytics", "Azure Monitor", "azure"),
    # --- AWS
    (r"amazon bedrock|\bbedrock\b", "Amazon Bedrock", "aws"),
    (r"sagemaker", "Amazon SageMaker", "aws"),
    (r"amazon s3|\bs3\b", "Amazon S3", "aws"),
    (r"\bec2\b", "Amazon EC2", "aws"),
    (r"aws lambda|\blambda\b", "AWS Lambda", "aws"),
    (r"dynamo ?db", "Amazon DynamoDB", "aws"),
    (r"\baurora\b|amazon rds|\brds\b", "Amazon RDS", "aws"),
    (r"\bsqs\b", "Amazon SQS", "aws"),
    (r"\bsns\b", "Amazon SNS", "aws"),
    (r"eventbridge", "Amazon EventBridge", "aws"),
    (r"cloudformation", "AWS CloudFormation", "aws"),
    (r"cloudwatch", "Amazon CloudWatch", "aws"),
    (r"\beks\b", "Amazon EKS", "aws"),
    (r"\becs\b|fargate", "Amazon ECS", "aws"),
    (r"kinesis", "Amazon Kinesis", "aws"),
    (r"route ?53", "Amazon Route 53", "aws"),
    (r"cloudfront", "Amazon CloudFront", "aws"),
    (r"secrets manager", "AWS Secrets Manager", "aws"),
    (r"step functions", "AWS Step Functions", "aws"),
    (r"elastic beanstalk", "AWS Elastic Beanstalk", "aws"),
    (r"\bcognito\b", "Amazon Cognito", "aws"),
    # --- Google Cloud
    (r"vertex ai|\bgemini\b", "Vertex AI", "gcp"),
    (r"bigquery|big query", "BigQuery", "gcp"),
    (r"cloud storage|\bgcs\b|gsutil", "Cloud Storage", "gcp"),
    (r"compute engine|\bgce\b", "Compute Engine", "gcp"),
    (r"\bgke\b|google kubernetes engine", "Google Kubernetes Engine", "gcp"),
    (r"cloud run", "Cloud Run", "gcp"),
    (r"cloud functions?", "Cloud Functions", "gcp"),
    (r"pub ?/? ?sub", "Pub/Sub", "gcp"),
    (r"cloud monitoring|stackdriver", "Cloud Monitoring", "gcp"),
    (r"cloud dns", "Cloud DNS", "gcp"),
    (r"cloud cdn", "Cloud CDN", "gcp"),
    (r"cloud workflows|gcp workflows|google workflows", "Cloud Workflows", "gcp"),
    (r"firestore", "Firestore", "gcp"),
    (r"spanner", "Cloud Spanner", "gcp"),
    (r"bigtable", "Bigtable", "gcp"),
    (r"app engine", "App Engine", "gcp"),
    (r"cloud sql", "Cloud SQL", "gcp"),
    (r"cloud build", "Cloud Build", "gcp"),
    (r"secret manager", "Secret Manager", "gcp"),
    (r"cloud iam", "Cloud IAM", "gcp"),
    # --- provider-neutral concepts
    (r"kubernetes|\bk8s\b", "Kubernetes", None),
    (r"serverless", "Serverless", None),
    (r"virtual machines?|\bvms?\b", "Virtual machines", None),
    (r"load balanc\w+", "Load balancing", None),
    (r"object storage", "Object storage", None),
    (r"\biam\b|identity and access", "Identity and access management", None),
    (r"\bvpc\b|virtual network", "Virtual networking", None),
    (r"\bcdn\b|content delivery", "Content delivery", None),
    (r"machine learning", "Machine learning", None),
    (r"monitoring|observability", "Monitoring", None),
    (r"data warehouse", "Data warehouse", None),
    (r"message queues?|messaging", "Messaging", None),
]
_COMPILED = [(re.compile(p, _I), name, pid) for p, name, pid in SERVICES]

# Words that mean "not just this one cloud": the router then looks at every provider even if one was named.
CROSS_CLOUD = re.compile(r"\b(?:equivalents?|alternatives?|counterparts?|other clouds?|across (?:the )?(?:clouds?|providers?)|multi-?cloud|"
                         r"each (?:cloud|provider)|all (?:three |the )?(?:clouds?|providers?)|which cloud|cloud providers?)\b", _I)


def find_services(text: str) -> list[tuple[str, str | None]]:
    """Service/concept mentions as (canonical name, provider id or None), most specific first. A match consumes its words."""
    found: list[tuple[str, str | None]] = []
    remaining = text
    for pattern, name, pid in _COMPILED:
        if pattern.search(remaining):
            if (name, pid) not in found:
                found.append((name, pid))
            remaining = pattern.sub(" ", remaining)
    return found


def detect(text: str) -> dict[str, dict]:
    """Evidence per provider: {id: {"score": float, "reasons": [str]}}. A score of 2 or more is a real signal; 1 (a weak hint) is not."""
    out: dict[str, dict] = {}

    def add(pid: str, points: float, why: str) -> None:
        e = out.setdefault(pid, {"score": 0.0, "reasons": []})
        e["score"] = min(6.0, e["score"] + points)
        if why not in e["reasons"]:
            e["reasons"].append(why)

    try:
        for p in PROVIDERS.values():
            named = p.names.search(text)
            if named:
                add(p.id, 3.0, f'you wrote "{named.group(0)}"')
            elif p.weak and (hint := p.weak.search(text)):
                add(p.id, 1.0, f'"{hint.group(0)}" hints at {p.short}')
            if p.symbols and (code := p.symbols.search(text)):
                add(p.id, 2.0, f'code identifier "{code.group(0)}"')
        for name, pid in find_services(text):
            if pid:
                add(pid, 2.0, f"service: {name}")
    except Exception:  # detection is advice, never a new way for a request to fail
        return {}
    return out


def by_source(source: str) -> Provider | None:
    return next((p for p in PROVIDERS.values() if p.docs_source == source), None)


def host_allowed(url: str, hosts: tuple[str, ...]) -> bool:
    from urllib.parse import urlparse
    try:
        u = urlparse(url)
    except ValueError:
        return False
    h = (u.hostname or "").lower()
    return u.scheme == "https" and any(h == x or h.endswith("." + x) for x in hosts)


SERVICE_PROVIDER = {name: pid for _, name, pid in SERVICES if pid}
_GLUE = {"with", "and", "vs", "vs.", "versus", "to", "than", "or", "between", "from", "for", "in", "on", "of", "the", "a", "an", "against"}
_GAP = "§"
_COMPARE_WORDS = {"compare", "comparison", "difference", "differences", "differ", "versus"}


def scope_query(query: str, pid: str, topics: list[str], cross_cloud: bool, many: bool) -> str:
    """The search text for ONE cloud when several are consulted. A comparison of named services is split ("Compare S3 with Azure Blob Storage"
    becomes "Amazon S3 Compare" for AWS and "Azure Blob Storage Compare" for Azure) so each documentation server is asked about its own
    product. Otherwise the question is kept whole and prefixed with the cloud's name: for "what is the AWS equivalent of Azure Key Vault" the
    other cloud's term IS the question."""
    p = PROVIDERS[pid]
    if not many:
        return query
    own = [t for t in topics if SERVICE_PROVIDER.get(t) == pid]
    if cross_cloud or not own:
        return query if p.names.search(query) else f"{p.short} {query}"
    rest = query
    for pattern, _, owner in _COMPILED:  # other clouds' services first (they contain the cloud's name), then bare cloud names
        if owner and owner != pid:
            rest = pattern.sub(f" {_GAP} ", rest)
    for other in PROVIDERS.values():
        if other.id != pid:
            rest = other.names.sub(f" {_GAP} ", rest)
    for any_cloud in PROVIDERS.values():  # a bare "Google" left over from "Google Cloud Storage" would otherwise reach every other cloud's search
        if any_cloud.weak:
            rest = any_cloud.weak.sub(f" {_GAP} ", rest)
    own_words = {w.lower() for name in own for w in name.split()}
    tokens = [_GAP if t.lower() in own_words else t for t in rest.split()]
    keep = []
    for i, t in enumerate(tokens):  # a connector next to something we removed ("with", "in") is left dangling: drop it too
        if t == _GAP:
            continue
        near_gap = (i > 0 and tokens[i - 1] == _GAP) or (i + 1 < len(tokens) and tokens[i + 1] == _GAP) or i + 1 == len(tokens)
        if t.lower() in _GLUE and near_gap:
            continue
        keep.append(t)
    keep = [t for t in keep if t.lower() not in _COMPARE_WORDS]
    return " ".join(own + (keep or ["overview", "features"]))



# ---- Concepts: the same job in each cloud ------------------------------------------------------------------------------------------
# One entry per kind of service. `services` are canonical names from SERVICES. `notes` are CURATED remarks about where the match is not
# one-to-one: they are the maintainers' knowledge, not text from the documentation, and the UI says so.
CONCEPTS_VERSION = "concepts-1"
CONCEPTS: list[dict] = [
    {"id": "queue", "label": "Message queue", "services": {"aws": "Amazon SQS", "azure": "Azure Service Bus", "gcp": "Pub/Sub"},
     "notes": {"azure": "Service Bus queues are the full-featured match; Azure Queue Storage is a simpler, cheaper option.",
               "gcp": "Pub/Sub is topic based: a pull subscription behaves like a queue. Cloud Tasks suits dispatching individual tasks."}},
    {"id": "topics", "label": "Topics and notifications", "services": {"aws": "Amazon SNS", "azure": "Azure Event Grid", "gcp": "Pub/Sub"},
     "notes": {"azure": "Service Bus topics also fan messages out to subscribers; Event Grid routes events."}},
    {"id": "streaming", "label": "Event streaming", "services": {"aws": "Amazon Kinesis", "azure": "Azure Event Hubs", "gcp": "Pub/Sub"},
     "notes": {"gcp": "Pub/Sub carries the stream; Dataflow is the service that processes it."}},
    {"id": "storage", "label": "Object storage", "services": {"aws": "Amazon S3", "azure": "Azure Blob Storage", "gcp": "Cloud Storage"}, "notes": {}},
    {"id": "functions", "label": "Serverless functions", "services": {"aws": "AWS Lambda", "azure": "Azure Functions", "gcp": "Cloud Functions"},
     "notes": {"gcp": "Google now brands this product Cloud Run functions."}},
    {"id": "nosql", "label": "NoSQL database", "services": {"aws": "Amazon DynamoDB", "azure": "Azure Cosmos DB", "gcp": "Firestore"},
     "notes": {"gcp": "Firestore is the document database; Bigtable is the match for wide-column workloads."}},
    {"id": "sql", "label": "Managed relational database", "services": {"aws": "Amazon RDS", "azure": "Azure SQL Database", "gcp": "Cloud SQL"}, "notes": {}},
    {"id": "vm", "label": "Virtual machines", "services": {"aws": "Amazon EC2", "azure": "Azure Virtual Machines", "gcp": "Compute Engine"}, "notes": {}},
    {"id": "k8s", "label": "Managed Kubernetes", "services": {"aws": "Amazon EKS", "azure": "Azure Kubernetes Service", "gcp": "Google Kubernetes Engine"}, "notes": {}},
    {"id": "containers", "label": "Serverless containers", "services": {"aws": "Amazon ECS", "azure": "Azure Container Apps", "gcp": "Cloud Run"},
     "notes": {"aws": "ECS on Fargate is the serverless option; AWS App Runner is a simpler one."}},
    {"id": "secrets", "label": "Secrets management", "services": {"aws": "AWS Secrets Manager", "azure": "Azure Key Vault", "gcp": "Secret Manager"},
     "notes": {"azure": "Key Vault also stores keys and certificates, which AWS splits across KMS and ACM."}},
    {"id": "warehouse", "label": "Data warehouse", "services": {"aws": "Amazon Redshift", "azure": "Azure Synapse Analytics", "gcp": "BigQuery"}, "notes": {}},
    {"id": "ml", "label": "ML platform", "services": {"aws": "Amazon SageMaker", "azure": "Azure Machine Learning", "gcp": "Vertex AI"}, "notes": {}},
    {"id": "llm", "label": "Foundation models", "services": {"aws": "Amazon Bedrock", "azure": "Azure OpenAI", "gcp": "Vertex AI"}, "notes": {}},
    {"id": "monitoring", "label": "Monitoring", "services": {"aws": "Amazon CloudWatch", "azure": "Azure Monitor", "gcp": "Cloud Monitoring"}, "notes": {}},
    {"id": "identity", "label": "Identity and access", "services": {"aws": "AWS IAM", "azure": "Microsoft Entra ID", "gcp": "Cloud IAM"},
     "notes": {"azure": "Entra ID is the directory; permissions on Azure resources are granted with Azure role-based access control."}},
    {"id": "dns", "label": "DNS", "services": {"aws": "Amazon Route 53", "azure": "Azure DNS", "gcp": "Cloud DNS"}, "notes": {}},
    {"id": "cdn", "label": "Content delivery network", "services": {"aws": "Amazon CloudFront", "azure": "Azure Front Door", "gcp": "Cloud CDN"}, "notes": {}},
    {"id": "workflow", "label": "Workflow orchestration", "services": {"aws": "AWS Step Functions", "azure": "Azure Logic Apps", "gcp": "Cloud Workflows"}, "notes": {}},
    {"id": "paas", "label": "App hosting (PaaS)", "services": {"aws": "AWS Elastic Beanstalk", "azure": "Azure App Service", "gcp": "App Engine"}, "notes": {}},
]
# A cloud-neutral phrase ("what is a message queue?") picks the concept without picking a cloud.
NEUTRAL_CONCEPT = {"Messaging": "queue", "Object storage": "storage", "Serverless": "functions", "Kubernetes": "k8s", "Data warehouse": "warehouse",
                   "Machine learning": "ml", "Monitoring": "monitoring", "Virtual machines": "vm", "Identity and access management": "identity",
                   "Content delivery": "cdn"}
_BY_ID = {c["id"]: c for c in CONCEPTS}
_SERVICE_CONCEPT: dict[str, str] = {}
for _c in CONCEPTS:
    for _svc in _c["services"].values():
        _SERVICE_CONCEPT.setdefault(_svc, _c["id"])  # a service in two concepts (Pub/Sub, Vertex AI) belongs to the first listed


def find_concept(topics: list[str]) -> dict | None:
    """The concept a question is about, from the service/concept names the NLP layer found: the concept with the most hits, ties to the first found.
    Returns the concept plus `matched`: the (provider id or None, service name) that triggered it."""
    votes: dict[str, list[tuple[str | None, str]]] = {}
    for t in topics or []:
        cid = _SERVICE_CONCEPT.get(t) or NEUTRAL_CONCEPT.get(t)
        if cid:
            votes.setdefault(cid, []).append((SERVICE_PROVIDER.get(t), t))
    if not votes:
        return None
    cid = max(votes, key=lambda k: len(votes[k]))  # max() keeps the first of equals
    return {**_BY_ID[cid], "matched": votes[cid]}
