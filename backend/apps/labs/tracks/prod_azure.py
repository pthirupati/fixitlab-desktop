"""Azure: AKS, Entra access, Bicep, Functions, data services, edge and private networking, governance, DevOps and hybrid links."""
from .product_kit import NAME, plab, verdict

G = {"--resource-group": "resource-group", "-g": "resource-group"}  # accepted and shown on every object


def _n(extra=None):
    return {"--name": NAME, "-n": NAME, **G, **(extra or {})}


def _aks_check(w):
    c, p = w["cluster"]["aks-shop"], w["nodepool"]["userpool"]
    good = c["power-state"] == "Running" and p["max-count"] >= 5 and p["enable-autoscaler"] and c["acr"] == "fixitlabacr"
    return verdict(good, "kubectl get pods -n shop: 6/6 Running", "kubectl get pods -n shop: 2 Running, 4 Pending (0/2 nodes available) / ImagePullBackOff (401 from fixitlabacr)")


plab("azure", "az-aks-pool-and-registry", "hard", "AKS Release Leaves Pods Pending and Unable to Pull",
     ticket="INC-5102: the shop release on aks-shop has four pods stuck; new images come from fixitlabacr.",
     symptom="Pods are Pending or in ImagePullBackOff.", goal="All shop pods run, with room to scale and permission to pull.",
     world={"cluster": {"aks-shop": {"power-state": "Running", "acr": "-", "sku": "Standard"}}, "nodepool": {"userpool": {"count": 2, "enable-autoscaler": False, "min-count": 2, "max-count": 2}, "systempool": {"count": 1, "enable-autoscaler": False, "min-count": 1, "max-count": 1}}},
     verbs=[("show", "az aks show", "cluster", _n()), ("set", "az aks update", "cluster", _n({"--attach-acr": ("acr", ["fixitlabacr"])})),
            ("list", "az aks nodepool list", "nodepool"), ("set", "az aks nodepool update", "nodepool", _n({"--enable-cluster-autoscaler": "enable-autoscaler", "--min-count": "min-count", "--max-count": "max-count"})),
            ("run", "az aks check-workload", _aks_check)],
     tasks=[("The cluster can pull from fixitlabacr", ("cluster/aks-shop/acr", "fixitlabacr")), ("The user pool autoscales to at least five nodes", [("nodepool/userpool/enable-autoscaler", True), ("nodepool/userpool/max-count", lambda v: v >= 5)]),
            ("All six shop pods are Running", lambda w: _aks_check(w)[0])],
     keep=("The system pool is left as it was and the user pool stays bounded", [("nodepool/systempool/max-count", 1), ("nodepool/userpool/max-count", lambda v: v <= 10)]),
     fix=["az aks update -n aks-shop --attach-acr fixitlabacr", "az aks nodepool update -n userpool --enable-cluster-autoscaler true --min-count 2 --max-count 6", "az aks check-workload"],
     damage=[["az aks nodepool update -n userpool --max-count 100"]],
     hints=["Two different pod states mean two different problems.", "Check the cluster's registry attachment and the user pool's autoscaler.", "Attach the ACR; give the user pool a sensible maximum."],
     learn=["AKS and ACR integration", "Cluster autoscaler"])


def _ca_check(w):
    p = w["policy"]["require-mfa-admins"]
    good = p["state"] == "enabled" and "Global Administrator" in p["include-roles"] and p["grant"] == "mfa" and "breakglass@fixitlab.local" in p["exclude-users"]
    return verdict(good, "sign-in (legacy password, admin): blocked pending MFA; break-glass: allowed", "sign-in (stolen password, admin): SUCCESS without MFA")


plab("azure", "az-conditional-access-admin-mfa", "medium", "Administrators Sign In With a Password Only",
     ticket="SEC-205: an admin password was used from abroad. The MFA policy exists but is in report-only and would also catch the break-glass account.",
     symptom="Admin sign-ins succeed without MFA.", goal="Admins must pass MFA, and the emergency account can still get in.",
     world={"policy": {"require-mfa-admins": {"state": "reportOnly", "include-roles": ["Global Administrator"], "exclude-users": [], "grant": "mfa"},
                       "block-legacy-auth": {"state": "enabled", "include-roles": ["All"], "exclude-users": [], "grant": "block"}}},
     verbs=[("list", "az ad conditional-access list", "policy"), ("show", "az ad conditional-access show", "policy", _n()),
            ("set", "az ad conditional-access update", "policy", _n({"--state": ("state", ["enabled", "disabled", "reportOnly"]), "--exclude-users": "exclude-users", "--grant": ("grant", ["mfa", "block", "none"])})),
            ("run", "az ad conditional-access what-if", _ca_check)],
     tasks=[("The break-glass account is excluded", ("policy/require-mfa-admins/exclude-users", ["breakglass@fixitlab.local"])),
            ("The policy is enforced, not report-only", ("policy/require-mfa-admins/state", "enabled")), ("A password-only admin sign-in is stopped", lambda w: _ca_check(w)[0])],
     keep=("Legacy authentication stays blocked", [("policy/block-legacy-auth/state", "enabled"), ("policy/block-legacy-auth/grant", "block")]),
     fix=["az ad conditional-access update -n require-mfa-admins --exclude-users breakglass@fixitlab.local", "az ad conditional-access update -n require-mfa-admins --state enabled", "az ad conditional-access what-if"],
     damage=[["az ad conditional-access update -n block-legacy-auth --state disabled"]],
     hints=["`what-if` shows what a sign-in would do today.", "Report-only records but does not enforce.", "Exclude the break-glass account before enforcing."], learn=["Conditional Access states", "Break-glass accounts"])


def _bicep_check(w):
    p = w["parameter"]["prod"]
    good = p["sku"] == "Standard_ZRS" and p["location"] == "centralindia" and not p["public-access"] and w["deployment"]["storage"]["state"] == "Succeeded"
    return verdict(good, "what-if: no changes", "what-if: ~ Microsoft.Storage/storageAccounts/fixitlabprodsa (template differs from policy)")


def _bicep_deploy(w, name, opts):
    p = w["parameter"]["prod"]
    good = p["location"] == "centralindia" and not p["public-access"] and p["sku"].startswith("Standard_")
    w["deployment"]["storage"]["state"] = "Succeeded" if good else "Failed"
    return good, "provisioningState: Succeeded" if good else "RequestDisallowedByPolicy: location must be centralindia and public blob access must be off"


plab("azure", "az-bicep-deployment-denied", "medium", "Bicep Deployment Rejected by Policy",
     ticket="INC-5121: the storage deployment from main.bicep fails with RequestDisallowedByPolicy. Production data must be zone redundant.",
     symptom="az deployment group create fails.", goal="The template deploys a compliant, zone-redundant storage account.",
     world={"parameter": {"prod": {"location": "eastus", "sku": "Standard_LRS", "public-access": True}}, "deployment": {"storage": {"state": "Failed"}}},
     verbs=[("show", "az bicep show-parameters", "parameter", _n()),
            ("set", "az bicep set-parameters", "parameter", _n({"--location": "location", "--sku": ("sku", ["Standard_LRS", "Standard_ZRS", "Standard_GRS", "Premium_LRS"]), "--allow-blob-public-access": "public-access"})),
            ("do", "az deployment group create", _bicep_deploy, _n({"--template-file": "template"})),
            ("run", "az deployment group what-if", _bicep_check)],
     tasks=[("Parameters satisfy the policy (region and no public access)", [("parameter/prod/location", "centralindia"), ("parameter/prod/public-access", False)]),
            ("The SKU is zone redundant", ("parameter/prod/sku", "Standard_ZRS")), ("The deployment succeeds and what-if shows no drift", lambda w: _bicep_check(w)[0])],
     keep=("The account stays in a standard tier", ("parameter/prod/sku", lambda v: v.startswith("Standard_"))),
     fix=["az bicep set-parameters -n prod --location centralindia --sku Standard_ZRS --allow-blob-public-access false", "az deployment group create --template-file main.bicep", "az deployment group what-if"],
     damage=[["az bicep set-parameters -n prod --sku Premium_LRS"]],
     hints=["Read the deployment error.", "Compare the parameter file with the policy in the error.", "ZRS is the zone-redundant standard SKU."], learn=["Bicep parameters", "Policy deny at deployment"])


def _fn_check(w):
    f = w["function"]["invoice-processor"]
    good = f["queue-setting"] == "invoices" and f["identity"] == "SystemAssigned" and "Storage Queue Data Message Processor" in f["roles"] and f["timeout-minutes"] >= 10
    return verdict(good, "queue length 0; 412 invoices processed", "queue length 412 and growing; function host: trigger not started or executions time out")


plab("azure", "az-function-queue-trigger", "medium", "Invoice Function Never Fires",
     ticket="INC-5140: the invoice queue grows; the function app was redeployed with an identity-based connection.", symptom="No executions since the redeploy.",
     goal="The function drains the queue without storage keys.",
     world={"function": {"invoice-processor": {"queue-setting": "invoice", "identity": "None", "roles": [], "timeout-minutes": 5, "connection": "identity"}}},
     verbs=[("show", "az functionapp show", "function", _n()), ("set", "az functionapp identity assign", "function", _n({"--identity": ("identity", ["SystemAssigned"])})),
            ("set", "az functionapp config appsettings set", "function", _n({"--queue-name": "queue-setting", "--timeout-minutes": "timeout-minutes", "--connection": ("connection", ["identity", "key"])})),
            ("set", "az role assignment create", "function", _n({"--role": "roles"})),
            ("run", "az functionapp logs tail", _fn_check)],
     tasks=[("The trigger watches the queue that exists (invoices)", ("function/invoice-processor/queue-setting", "invoices")),
            ("The app has an identity with permission to process queue messages", [("function/invoice-processor/identity", "SystemAssigned"), ("function/invoice-processor/roles", lambda v: "Storage Queue Data Message Processor" in v)]),
            ("Long invoices finish and the queue drains", lambda w: _fn_check(w)[0])],
     keep=("No account key is introduced", ("function/invoice-processor/connection", "identity")),
     fix=["az functionapp identity assign -n invoice-processor --identity SystemAssigned", "az role assignment create -n invoice-processor --role 'Storage Queue Data Message Processor'",
          "az functionapp config appsettings set -n invoice-processor --queue-name invoices --timeout-minutes 10", "az functionapp logs tail"],
     damage=[["az functionapp config appsettings set -n invoice-processor --connection key"]],
     hints=["Check the trigger's queue name against the portal: the queue is `invoices`.", "An identity-based connection needs an identity and a data role.", "Large invoices take 8 minutes."],
     learn=["Queue triggers", "Identity-based connections"])


def _cosmos_check(w):
    c = w["container"]["carts"]
    good = (c["max-throughput"] >= 4000 and c["autoscale"]) and c["consistency"] == "Session"
    return verdict(good, "last hour: 0 requests rate limited (429)", "last hour: 31% of requests returned 429 (request rate too large)" if c["consistency"] == "Session" or c["max-throughput"] < 4000 else "reads cost twice the RU and latency is high (Strong consistency)")


plab("azure", "az-cosmos-throttled", "medium", "Shopping Cart Requests Return 429",
     ticket="INC-5152: cart writes fail at peak. The Cosmos container has 400 RU/s and someone raised consistency to Strong while debugging.",
     symptom="429 Too Many Requests at peak.", goal="The container absorbs the peak of 3500 RU/s without paying for it all day.",
     world={"container": {"carts": {"max-throughput": 400, "autoscale": False, "consistency": "Strong", "partition-key": "/userId"}}},
     verbs=[("show", "az cosmosdb sql container show", "container", _n()),
            ("set", "az cosmosdb sql container throughput update", "container", _n({"--max-throughput": "max-throughput", "--autoscale": "autoscale"})),
            ("set", "az cosmosdb update", "container", _n({"--default-consistency-level": ("consistency", ["Strong", "BoundedStaleness", "Session", "Eventual"])})),
            ("run", "az cosmosdb metrics", _cosmos_check)],
     tasks=[("Autoscale covers the 3500 RU/s peak (max 4000 or more)", [("container/carts/autoscale", True), ("container/carts/max-throughput", lambda v: v >= 4000)]),
            ("Consistency is back to Session", ("container/carts/consistency", "Session")), ("No requests are rate limited", lambda w: _cosmos_check(w)[0])],
     keep=("Throughput is not absurdly over-provisioned", ("container/carts/max-throughput", lambda v: v <= 10000)),
     fix=["az cosmosdb sql container throughput update -n carts --autoscale true --max-throughput 4000", "az cosmosdb update -n carts --default-consistency-level Session", "az cosmosdb metrics"],
     damage=[["az cosmosdb sql container throughput update -n carts --max-throughput 100000"]],
     hints=["`az cosmosdb metrics` shows the throttling.", "Autoscale scales between 10% and 100% of its maximum.", "Session consistency is the application's expectation."], learn=["Request units and autoscale", "Consistency levels"])


def _sql_check(w):
    s = w["sqldb"]["orders"]
    good = "10.30.2.0/24" in s["allowed-subnets"] and s["tier"] in ("S3", "P1") and s["public-network"] == "Enabled" and not s["allow-all-azure"]
    return verdict(good, "SELECT 1: ok; DTU 41%", "login timeout from app subnet, or DTU 100% and queries queueing")


plab("azure", "az-sql-database-blocked-and-slow", "medium", "Orders App Cannot Reach Azure SQL and DTU Is Pinned",
     ticket="INC-5160: after the app moved to subnet 10.30.2.0/24, logins time out; before that the database sat at 100% DTU.",
     symptom="Error 40615: client is not allowed to access the server.", goal="The app subnet connects and the database has headroom.",
     world={"sqldb": {"orders": {"tier": "S0", "allowed-subnets": ["10.30.1.0/24"], "public-network": "Enabled", "allow-all-azure": False}}},
     verbs=[("show", "az sql db show", "sqldb", _n()), ("set", "az sql db update", "sqldb", _n({"--service-objective": ("tier", ["S0", "S1", "S3", "P1", "P6"])})),
            ("set", "az sql server vnet-rule create", "sqldb", _n({"--subnet": "allowed-subnets"})),
            ("set", "az sql server firewall-rule create", "sqldb", _n({"--allow-all-azure-ips": "allow-all-azure"})),
            ("run", "az sql db test-connection", _sql_check)],
     tasks=[("The app subnet is allowed (and the old one kept)", ("sqldb/orders/allowed-subnets", lambda v: {"10.30.1.0/24", "10.30.2.0/24"} <= set(v))),
            ("The tier has headroom (S3 or P1)", ("sqldb/orders/tier", lambda v: v in ("S3", "P1"))), ("The app connects and queries run", lambda w: _sql_check(w)[0])],
     keep=("The server is not opened to every Azure tenant", ("sqldb/orders/allow-all-azure", False)),
     fix=["az sql server vnet-rule create -n orders --subnet 10.30.1.0/24,10.30.2.0/24", "az sql db update -n orders --service-objective S3", "az sql db test-connection"],
     damage=[["az sql server firewall-rule create -n orders --allow-all-azure-ips true"]],
     hints=["Two symptoms: connectivity and capacity.", "A virtual network rule admits a subnet.", "The rule list given replaces the old one; keep 10.30.1.0/24."], learn=["SQL virtual network rules", "Service objectives"])


def _fd_check(w):
    o, r = w["origin"], w["route"]["default"]
    good = r["protocol"] == "HttpsOnly" and r["waf-mode"] == "Prevention" and all(x["host-header"] == "shop.fixitlab.local" for x in o.values()) and o["secondary"]["enabled"] and o["primary"]["priority"] < o["secondary"]["priority"]
    return verdict(good, "GET https://shop.fixitlab.local: 200 from primary; failover probe: 200 from secondary", "502 from Front Door or no failover: check host header, origin state and priority")


plab("azure", "az-front-door-origins", "hard", "Front Door Returns 502 and Would Not Fail Over",
     ticket="INC-5171: the shop behind Front Door answers 502; the DR origin is disabled and the WAF is only detecting.",
     symptom="502 Bad Gateway at the edge.", goal="Traffic reaches the primary, fails over to the secondary, and the WAF blocks.",
     world={"origin": {"primary": {"host-header": "shop-blue.azurewebsites.net", "priority": 1, "enabled": True}, "secondary": {"host-header": "shop-dr.azurewebsites.net", "priority": 1, "enabled": False}},
            "route": {"default": {"protocol": "HttpsOnly", "waf-mode": "Detection"}}},
     verbs=[("list", "az afd origin list", "origin"), ("set", "az afd origin update", "origin", _n({"--host-header": "host-header", "--priority": "priority", "--enabled-state": "enabled"})),
            ("show", "az afd route show", "route", _n()), ("set", "az afd route update", "route", _n({"--forwarding-protocol": ("protocol", ["HttpOnly", "HttpsOnly", "MatchRequest"]), "--waf-mode": ("waf-mode", ["Detection", "Prevention"])})),
            ("run", "az afd check-endpoint", _fd_check)],
     tasks=[("Both origins send the site's host header", lambda w: all(x["host-header"] == "shop.fixitlab.local" for x in w["origin"].values())),
            ("The secondary is enabled with a lower preference than the primary", lambda w: w["origin"]["secondary"]["enabled"] and w["origin"]["primary"]["priority"] < w["origin"]["secondary"]["priority"]),
            ("The WAF is in prevention mode", ("route/default/waf-mode", "Prevention")), ("The endpoint answers and fails over", lambda w: _fd_check(w)[0])],
     keep=("Traffic to origins stays HTTPS", ("route/default/protocol", "HttpsOnly")),
     fix=["az afd origin update -n primary --host-header shop.fixitlab.local", "az afd origin update -n secondary --host-header shop.fixitlab.local --priority 2 --enabled-state enabled",
          "az afd route update -n default --waf-mode Prevention", "az afd check-endpoint"],
     damage=[["az afd route update -n default --forwarding-protocol HttpOnly"]],
     hints=["List the origins and look at what differs from the public name.", "Priority 1 is preferred; equal priorities share traffic.", "Detection logs, Prevention blocks."], learn=["Front Door origins and priority", "Host header and WAF mode"])


def _agw_check(w):
    p, s = w["probe"]["probe-api"], w["http-setting"]["api"]
    good = p["path"] == "/healthz" and p["port"] == 8443 and p["protocol"] == "Https" and s["port"] == 8443 and s["trusted-root"] == "fixitlab-ca"
    return verdict(good, "backend health: api-prod-01 Healthy", "backend health: api-prod-01 Unhealthy (probe failed or certificate not trusted)")


plab("azure", "az-appgw-unhealthy-backend", "medium", "Application Gateway Marks the API Unhealthy",
     ticket="INC-5180: the API moved to HTTPS on 8443 and Application Gateway now returns 502.", symptom="Backend health shows Unhealthy.",
     goal="The gateway probes and forwards to api-prod-01 over end-to-end TLS.",
     world={"probe": {"probe-api": {"protocol": "Http", "port": 80, "path": "/"}}, "http-setting": {"api": {"port": 80, "trusted-root": "-"}}},
     verbs=[("show", "az network application-gateway probe show", "probe", _n()),
            ("set", "az network application-gateway probe update", "probe", _n({"--protocol": ("protocol", ["Http", "Https"]), "--port": "port", "--path": "path"})),
            ("show", "az network application-gateway http-settings show", "http-setting", _n()),
            ("set", "az network application-gateway http-settings update", "http-setting", _n({"--port": "port", "--root-cert": ("trusted-root", ["fixitlab-ca"])})),
            ("run", "az network application-gateway show-backend-health", _agw_check)],
     tasks=[("The probe checks the health endpoint over HTTPS on 8443", [("probe/probe-api/protocol", "Https"), ("probe/probe-api/port", 8443), ("probe/probe-api/path", "/healthz")]),
            ("Requests are forwarded to 8443 trusting the internal CA", [("http-setting/api/port", 8443), ("http-setting/api/trusted-root", "fixitlab-ca")]),
            ("The backend is Healthy", lambda w: _agw_check(w)[0])],
     keep=("The probe still targets a health path", ("probe/probe-api/path", lambda v: v.startswith("/"))),
     fix=["az network application-gateway probe update -n probe-api --protocol Https --port 8443 --path /healthz",
          "az network application-gateway http-settings update -n api --port 8443 --root-cert fixitlab-ca", "az network application-gateway show-backend-health"],
     damage=[["az network application-gateway probe update -n probe-api --path healthz-off"]],
     hints=["`show-backend-health` first.", "The probe and the HTTP setting are configured separately.", "The app serves /healthz on 8443 with a certificate from fixitlab-ca."], learn=["Probes and HTTP settings", "End-to-end TLS"])


def _pe_check(w):
    z, s, p = w["dns-zone"]["privatelink.blob.core.windows.net"], w["storage-account"]["fixitlabdata"], w["private-endpoint"]["pe-data"]
    good = p["connection"] == "Approved" and "vnet-prod" in z["linked-vnets"] and z["a-record"] == "10.30.9.4" and s["public-network"] == "Disabled"
    return verdict(good, "nslookup fixitlabdata.blob.core.windows.net -> 10.30.9.4 (private); download ok", "resolves to a public address or the download is refused (403)")


plab("azure", "az-private-endpoint-dns", "hard", "Private Endpoint Created but Traffic Still Goes Public",
     ticket="SEC-231: the storage account must be reachable only privately. The endpoint exists; clients still resolve the public address.",
     symptom="nslookup returns a public IP.", goal="Clients in vnet-prod resolve the private address and public access is off.",
     world={"private-endpoint": {"pe-data": {"connection": "Pending", "ip": "10.30.9.4"}}, "dns-zone": {"privatelink.blob.core.windows.net": {"linked-vnets": ["vnet-dev"], "a-record": "-"}},
            "storage-account": {"fixitlabdata": {"public-network": "Enabled"}}},
     verbs=[("show", "az network private-endpoint show", "private-endpoint", _n()),
            ("set", "az network private-endpoint-connection approve", "private-endpoint", _n({"--status": ("connection", ["Approved"])})),
            ("show", "az network private-dns zone show", "dns-zone", _n()),
            ("set", "az network private-dns link vnet create", "dns-zone", _n({"--virtual-networks": "linked-vnets"})),
            ("set", "az network private-dns record-set a add-record", "dns-zone", _n({"--ipv4-address": "a-record"})),
            ("show", "az storage account show", "storage-account", _n()),
            ("set", "az storage account update", "storage-account", _n({"--public-network-access": ("public-network", ["Enabled", "Disabled"])})),
            ("run", "az network watcher test-connectivity", _pe_check)],
     tasks=[("The endpoint connection is approved", ("private-endpoint/pe-data/connection", "Approved")),
            ("The private zone is linked to vnet-prod and holds the endpoint's address", [("dns-zone/privatelink.blob.core.windows.net/linked-vnets", lambda v: "vnet-prod" in v), ("dns-zone/privatelink.blob.core.windows.net/a-record", "10.30.9.4")]),
            ("Public network access is disabled", ("storage-account/fixitlabdata/public-network", "Disabled")), ("Clients download over the private address", lambda w: _pe_check(w)[0])],
     keep=("The development link stays", ("dns-zone/privatelink.blob.core.windows.net/linked-vnets", lambda v: "vnet-dev" in v)),
     fix=["az network private-endpoint-connection approve -n pe-data --status Approved", "az network private-dns link vnet create -n privatelink.blob.core.windows.net --virtual-networks vnet-dev,vnet-prod",
          "az network private-dns record-set a add-record -n privatelink.blob.core.windows.net --ipv4-address 10.30.9.4", "az storage account update -n fixitlabdata --public-network-access Disabled"],
     damage=[["az network private-dns link vnet create -n privatelink.blob.core.windows.net --virtual-networks vnet-prod"]],
     hints=["Check connection state, DNS zone, then the account.", "A private zone only answers for linked networks; the link list replaces the old one.", "Disable public access last."],
     learn=["Private endpoints", "Private DNS zones"])


def _mg_check(w):
    s, a = w["subscription"]["sub-dev"], w["assignment"]["allowed-locations"]
    good = s["management-group"] == "mg-workloads" and a["scope"] == "mg-workloads" and a["enforcement"] == "Default"
    return verdict(good, "compliance: new resources outside centralindia are denied in sub-dev", "compliance: sub-dev can create resources in any region")


plab("azure", "az-management-group-policy-scope", "medium", "A Subscription Escapes the Region Policy",
     ticket="AUD-40: resources appeared in West Europe from sub-dev.", symptom="The allowed-locations policy does not apply to sub-dev.",
     goal="The policy is inherited by every workload subscription.",
     world={"management-group": {"mg-workloads": {"parent": "root"}, "mg-sandbox": {"parent": "root"}},
            "subscription": {"sub-prod": {"management-group": "mg-workloads"}, "sub-dev": {"management-group": "mg-sandbox"}},
            "assignment": {"allowed-locations": {"scope": "sub-prod", "enforcement": "DoNotEnforce"}}},
     verbs=[("list", "az account management-group list", "management-group"), ("list", "az account list", "subscription"),
            ("set", "az account management-group subscription add", "subscription", {"--subscription": NAME, "--name": "management-group"}),
            ("show", "az policy assignment show", "assignment", _n()),
            ("set", "az policy assignment update", "assignment", _n({"--scope": "scope", "--enforcement-mode": ("enforcement", ["Default", "DoNotEnforce"])})),
            ("run", "az policy state summarize", _mg_check)],
     tasks=[("sub-dev sits under mg-workloads", ("subscription/sub-dev/management-group", "mg-workloads")), ("The policy is assigned at mg-workloads", ("assignment/allowed-locations/scope", "mg-workloads")),
            ("It is enforced", lambda w: _mg_check(w)[0])],
     keep=("Production stays in its group", ("subscription/sub-prod/management-group", "mg-workloads")),
     fix=["az account management-group subscription add --subscription sub-dev --name mg-workloads", "az policy assignment update -n allowed-locations --scope mg-workloads --enforcement-mode Default"],
     damage=[["az account management-group subscription add --subscription sub-prod --name mg-sandbox"]],
     hints=["Look at where each subscription sits and where the policy is assigned.", "Assignments inherit downward from their scope.", "DoNotEnforce only reports."], learn=["Management group inheritance", "Policy enforcement mode"])


def _devops_check(w):
    p, e = w["pipeline"]["shop-cd"], w["environment"]["production"]
    good = p["service-connection"] == "sc-shop-oidc" and e["approvers"] and p["trigger-branch"] == "main"
    return verdict(good, "run 482: waiting for approval, then succeeded", "run 482: failed (service connection uses an expired secret) or deploys without approval")


plab("azure", "az-devops-pipeline-connection", "medium", "Azure DevOps Deployment Fails on an Expired Secret",
     ticket="INC-5190: shop-cd fails to log in. Security wants workload identity federation and an approval on production.",
     symptom="AADSTS7000222: the provided client secret keys are expired.", goal="The pipeline deploys main with federated credentials and an approval.",
     world={"service-connection": {"sc-shop-secret": {"auth": "secret", "state": "expired"}, "sc-shop-oidc": {"auth": "workloadIdentity", "state": "ready"}},
            "pipeline": {"shop-cd": {"service-connection": "sc-shop-secret", "trigger-branch": "*"}}, "environment": {"production": {"approvers": []}}},
     verbs=[("list", "az devops service-endpoint list", "service-connection"), ("show", "az pipelines show", "pipeline", _n()),
            ("set", "az pipelines variable update", "pipeline", _n({"--service-connection": ("service-connection", ["sc-shop-secret", "sc-shop-oidc"]), "--trigger-branch": "trigger-branch"})),
            ("show", "az devops environment show", "environment", _n()), ("set", "az devops environment check create", "environment", _n({"--approvers": "approvers"})),
            ("run", "az pipelines run", _devops_check)],
     tasks=[("The pipeline uses the federated service connection", ("pipeline/shop-cd/service-connection", "sc-shop-oidc")), ("Only main triggers it", ("pipeline/shop-cd/trigger-branch", "main")),
            ("Production needs an approver and the run succeeds", lambda w: _devops_check(w)[0])],
     keep=("The release manager is among the approvers when any are set", ("environment/production/approvers", lambda v: not v or "release-manager@fixitlab.local" in v)),
     fix=["az pipelines variable update -n shop-cd --service-connection sc-shop-oidc --trigger-branch main", "az devops environment check create -n production --approvers release-manager@fixitlab.local", "az pipelines run"],
     damage=[["az devops environment check create -n production --approvers intern@fixitlab.local"]],
     hints=["List the service connections.", "Federated credentials have no secret to expire.", "Approvals are checks on the environment."], learn=["Workload identity federation", "Environment checks"])


def _aca_check(w):
    a = w["containerapp"]["quote-api"]
    good = a["target-port"] == 8080 and a["ingress"] == "external" and a["min-replicas"] >= 1 and a["revision-mode"] == "Single"
    return verdict(good, "GET /quote: 200 in 120 ms", "502/504: ingress does not reach the container, or the first request times out during cold start")


plab("azure", "az-container-app-ingress", "easy", "Container App Answers 502 and Cold Starts",
     ticket="INC-5196: quote-api on Container Apps returns 502; when it does answer, the first request takes 40 seconds. The container listens on 8080.",
     symptom="502 from the ingress.", goal="The public endpoint answers quickly.",
     world={"containerapp": {"quote-api": {"target-port": 80, "ingress": "external", "min-replicas": 0, "max-replicas": 5, "revision-mode": "Single"}}},
     verbs=[("show", "az containerapp show", "containerapp", _n()), ("set", "az containerapp ingress update", "containerapp", _n({"--target-port": "target-port", "--type": ("ingress", ["external", "internal"])})),
            ("set", "az containerapp update", "containerapp", _n({"--min-replicas": "min-replicas", "--max-replicas": "max-replicas"})), ("run", "az containerapp logs show", _aca_check)],
     tasks=[("Ingress forwards to the container's port", ("containerapp/quote-api/target-port", 8080)), ("At least one replica stays warm", ("containerapp/quote-api/min-replicas", lambda v: v >= 1)),
            ("The endpoint answers", lambda w: _aca_check(w)[0])],
     keep=("The app stays public and bounded", [("containerapp/quote-api/ingress", "external"), ("containerapp/quote-api/max-replicas", lambda v: v <= 10)]),
     fix=["az containerapp ingress update -n quote-api --target-port 8080", "az containerapp update -n quote-api --min-replicas 1", "az containerapp logs show"],
     damage=[["az containerapp ingress update -n quote-api --type internal"]],
     hints=["Compare the ingress target port with what the container listens on.", "Scale to zero means a cold start.", "One warm replica is enough."], learn=["Container Apps ingress", "Scale rules"])


def _vpn_check(w):
    c, e = w["vpn-connection"]["to-dc1"], w["expressroute"]["er-dc1"]
    good = c["shared-key"] == "dc1-psk-2027" and c["ike-version"] == "IKEv2" and c["local-prefixes"] == ["192.168.10.0/24", "10.20.30.0/24"] and e["peering-state"] == "Enabled"
    return verdict(good, "ping db-prod-01 10.20.30.43 from Azure: 2 ms over ExpressRoute; VPN backup Connected", "VPN connection NotConnected, or on-premises routes missing; no working path to db-prod-01")


plab("azure", "az-vpn-and-expressroute", "hard", "Azure Cannot Reach the Data Centre on Either Path",
     ticket="INC-5201: the ExpressRoute private peering was disabled during maintenance and the backup VPN never connected. DC1 uses IKEv2 and key dc1-psk-2027.",
     symptom="Hosts in Azure cannot reach db-prod-01.", goal="ExpressRoute carries traffic again and the VPN backup is Connected with both on-premises prefixes.",
     world={"vpn-connection": {"to-dc1": {"shared-key": "old-psk", "ike-version": "IKEv1", "local-prefixes": ["192.168.10.0/24"], "routing-weight": 10}},
            "expressroute": {"er-dc1": {"peering-state": "Disabled", "routing-weight": 100}}},
     verbs=[("show", "az network vpn-connection show", "vpn-connection", _n()),
            ("set", "az network vpn-connection update", "vpn-connection", _n({"--shared-key": "shared-key", "--ike-version": ("ike-version", ["IKEv1", "IKEv2"]), "--routing-weight": "routing-weight"})),
            ("set", "az network local-gateway update", "vpn-connection", _n({"--local-address-prefixes": "local-prefixes"})),
            ("show", "az network express-route peering show", "expressroute", _n()), ("set", "az network express-route peering update", "expressroute", _n({"--state": ("peering-state", ["Enabled", "Disabled"])})),
            ("run", "az network watcher test-connectivity", _vpn_check)],
     tasks=[("ExpressRoute private peering is enabled", ("expressroute/er-dc1/peering-state", "Enabled")), ("The VPN uses IKEv2 with the agreed key", [("vpn-connection/to-dc1/ike-version", "IKEv2"), ("vpn-connection/to-dc1/shared-key", "dc1-psk-2027")]),
            ("Both on-premises prefixes are advertised", ("vpn-connection/to-dc1/local-prefixes", ["192.168.10.0/24", "10.20.30.0/24"])), ("db-prod-01 answers from Azure", lambda w: _vpn_check(w)[0])],
     keep=("ExpressRoute stays preferred over the VPN", lambda w: w["expressroute"]["er-dc1"]["routing-weight"] > w["vpn-connection"]["to-dc1"]["routing-weight"]),
     fix=["az network express-route peering update -n er-dc1 --state Enabled", "az network vpn-connection update -n to-dc1 --ike-version IKEv2 --shared-key dc1-psk-2027",
          "az network local-gateway update -n to-dc1 --local-address-prefixes 192.168.10.0/24,10.20.30.0/24", "az network watcher test-connectivity"],
     damage=[["az network vpn-connection update -n to-dc1 --routing-weight 200"]],
     hints=["There are two paths; inspect both.", "The VPN needs matching IKE version and key, and must know the on-premises networks.", "db-prod-01 is 10.20.30.43."], learn=["ExpressRoute peering", "Site-to-site VPN parameters"])
