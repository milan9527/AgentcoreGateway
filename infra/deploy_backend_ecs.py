"""
Deploy gaming-api + agent-backend to ECS Fargate.

Creates:
  - ECR repos for both images
  - ECS cluster
  - Task definition with both containers (sidecar pattern)
  - ALB with path-based routing
  - ECS service
  - IAM task role with Bedrock + AgentCore + Cognito permissions

The gaming API and agent backend run as two containers in the same task,
communicating via localhost (awsvpc networking).
"""

import boto3
import json
import time
import subprocess
import base64
import os
import sys

REGION = "us-east-1"
CLUSTER_NAME = "nexus-gaming"
SERVICE_NAME = "nexus-backend"
LOG_GROUP = "/ecs/nexus-gaming"

ecs = boto3.client("ecs", region_name=REGION)
ecr = boto3.client("ecr", region_name=REGION)
ec2 = boto3.client("ec2", region_name=REGION)
elbv2 = boto3.client("elbv2", region_name=REGION)
iam = boto3.client("iam", region_name=REGION)
sts = boto3.client("sts", region_name=REGION)
logs_client = boto3.client("logs", region_name=REGION)

ACCOUNT = sts.get_caller_identity()["Account"]
ECR_BASE = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com"

# Load gateway config for env vars
with open(os.path.join(os.path.dirname(__file__), "gateway_config.json")) as f:
    GW_CONFIG = json.load(f)

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")


# ── Helpers ──────────────────────────────────────────────────────────────────

def run(cmd, **kwargs):
    print(f"    $ {' '.join(cmd[:4])}...")
    subprocess.run(cmd, check=True, capture_output=True, **kwargs)


def ecr_login():
    token = ecr.get_authorization_token()["authorizationData"][0]
    user, pw = base64.b64decode(token["authorizationToken"]).decode().split(":")
    subprocess.run(
        ["docker", "login", "--username", user, "--password-stdin", token["proxyEndpoint"]],
        input=pw.encode(), check=True, capture_output=True,
    )
    print("  ✅ ECR login")


def ensure_ecr_repo(name):
    try:
        resp = ecr.describe_repositories(repositoryNames=[name])
        return resp["repositories"][0]["repositoryUri"]
    except ecr.exceptions.RepositoryNotFoundException:
        resp = ecr.create_repository(repositoryName=name)
        return resp["repository"]["repositoryUri"]


def build_and_push(name, context_dir):
    uri = ensure_ecr_repo(name)
    tag = f"{uri}:latest"
    print(f"  Building {name}...")
    run(["docker", "build", "-t", tag, context_dir])
    print(f"  Pushing {name}...")
    run(["docker", "push", tag])
    print(f"  ✅ {tag}")
    return tag


def ensure_log_group():
    try:
        logs_client.create_log_group(logGroupName=LOG_GROUP)
    except logs_client.exceptions.ResourceAlreadyExistsException:
        pass


def ensure_cluster():
    resp = ecs.describe_clusters(clusters=[CLUSTER_NAME])
    for c in resp.get("clusters", []):
        if c["status"] == "ACTIVE":
            return c["clusterArn"]
    resp = ecs.create_cluster(clusterName=CLUSTER_NAME)
    return resp["cluster"]["clusterArn"]


def get_vpc_info():
    """Get VPC, subnets (2 AZs), and create a security group for the ECS tasks."""
    # Use default VPC
    vpcs = ec2.describe_vpcs(Filters=[{"Name": "isDefault", "Values": ["true"]}])
    vpc_id = vpcs["Vpcs"][0]["VpcId"]

    subnets = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])
    azs_seen = set()
    subnet_ids = []
    for s in subnets["Subnets"]:
        if s["AvailabilityZone"] not in azs_seen:
            subnet_ids.append(s["SubnetId"])
            azs_seen.add(s["AvailabilityZone"])
        if len(subnet_ids) >= 2:
            break

    # Create or find security group
    sg_name = "nexus-gaming-ecs-sg"
    sgs = ec2.describe_security_groups(Filters=[
        {"Name": "group-name", "Values": [sg_name]},
        {"Name": "vpc-id", "Values": [vpc_id]},
    ])
    if sgs["SecurityGroups"]:
        sg_id = sgs["SecurityGroups"][0]["GroupId"]
    else:
        resp = ec2.create_security_group(
            GroupName=sg_name, Description="Nexus Gaming ECS tasks", VpcId=vpc_id,
        )
        sg_id = resp["GroupId"]
        ec2.authorize_security_group_ingress(
            GroupId=sg_id,
            IpPermissions=[
                {"IpProtocol": "tcp", "FromPort": 8000, "ToPort": 8000, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
                {"IpProtocol": "tcp", "FromPort": 8080, "ToPort": 8080, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            ],
        )

    return vpc_id, subnet_ids, sg_id


# ── IAM Roles ────────────────────────────────────────────────────────────────

def ensure_execution_role():
    """ECS task execution role (pull images, write logs)."""
    name = "nexusGamingEcsExecRole"
    try:
        return iam.get_role(RoleName=name)["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(
            RoleName=name,
            AssumeRolePolicyDocument=json.dumps({
                "Version": "2012-10-17",
                "Statement": [{"Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}],
            }),
        )
        iam.attach_role_policy(RoleName=name, PolicyArn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy")
        time.sleep(8)
        return role["Role"]["Arn"]


def ensure_task_role():
    """ECS task role (Bedrock, AgentCore, Cognito access at runtime)."""
    name = "nexusGamingEcsTaskRole"
    try:
        return iam.get_role(RoleName=name)["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(
            RoleName=name,
            AssumeRolePolicyDocument=json.dumps({
                "Version": "2012-10-17",
                "Statement": [{"Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}],
            }),
        )
        iam.put_role_policy(
            RoleName=name,
            PolicyName="NexusGamingAccess",
            PolicyDocument=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": [
                            "bedrock:InvokeModel",
                            "bedrock:InvokeModelWithResponseStream",
                            "bedrock-agentcore:*",
                        ],
                        "Resource": "*",
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "cognito-idp:InitiateAuth",
                            "cognito-idp:RespondToAuthChallenge",
                        ],
                        "Resource": f"arn:aws:cognito-idp:{REGION}:{ACCOUNT}:userpool/{GW_CONFIG['client_info']['user_pool_id']}",
                    },
                ],
            }),
        )
        time.sleep(8)
        return role["Role"]["Arn"]


# ── Task Definition ──────────────────────────────────────────────────────────

def register_task(gaming_image, backend_image, exec_role, task_role):
    """Register ECS task with gaming-api + agent-backend as sidecar containers."""
    ci = GW_CONFIG["client_info"]

    backend_env = [
        {"name": "GATEWAY_URL", "value": GW_CONFIG["gateway_url"]},
        {"name": "AWS_REGION", "value": REGION},
        {"name": "COGNITO_POOL_ID", "value": ci["user_pool_id"]},
        {"name": "COGNITO_CLIENT_ID", "value": ci["client_id"]},
        {"name": "COGNITO_CLIENT_SECRET", "value": ci["client_secret"]},
        {"name": "COGNITO_DOMAIN_PREFIX", "value": ci["domain"]},
        {"name": "COGNITO_SCOPE", "value": ci["scope"]},
        {"name": "COGNITO_TOKEN_ENDPOINT", "value": ci["token_endpoint"]},
        {"name": "COGNITO_PUBLIC_CLIENT_ID", "value": GW_CONFIG["public_client_id"]},
        {"name": "COGNITO_DOMAIN", "value": GW_CONFIG["cognito_domain"]},
        {"name": "CALLBACK_URL", "value": GW_CONFIG.get("callback_url", "")},
        {"name": "LOGIN_URL", "value": GW_CONFIG.get("login_url", "")},
        {"name": "WORKLOAD_IDENTITY_ID", "value": GW_CONFIG.get("workload_identity_id", "")},
        {"name": "MODEL_ID", "value": "global.anthropic.claude-sonnet-4-20250514-v1:0"},
    ]

    log_opts = lambda name: {
        "logDriver": "awslogs",
        "options": {"awslogs-group": LOG_GROUP, "awslogs-region": REGION, "awslogs-stream-prefix": name},
    }

    resp = ecs.register_task_definition(
        family=SERVICE_NAME,
        networkMode="awsvpc",
        requiresCompatibilities=["FARGATE"],
        cpu="1024",
        memory="3072",
        executionRoleArn=exec_role,
        taskRoleArn=task_role,
        runtimePlatform={
            "cpuArchitecture": "ARM64",
            "operatingSystemFamily": "LINUX",
        },
        containerDefinitions=[
            {
                "name": "gaming-api",
                "image": gaming_image,
                "essential": True,
                "portMappings": [{"containerPort": 8080, "protocol": "tcp"}],
                "healthCheck": {
                    "command": ["CMD-SHELL", "curl -f http://localhost:8080/health || exit 1"],
                    "interval": 15, "timeout": 5, "retries": 3, "startPeriod": 10,
                },
                "logConfiguration": log_opts("gaming-api"),
            },
            {
                "name": "agent-backend",
                "image": backend_image,
                "essential": True,
                "portMappings": [{"containerPort": 8000, "protocol": "tcp"}],
                "environment": backend_env,
                "dependsOn": [{"containerName": "gaming-api", "condition": "HEALTHY"}],
                "healthCheck": {
                    "command": ["CMD-SHELL", "curl -f http://localhost:8000/health || exit 1"],
                    "interval": 15, "timeout": 5, "retries": 3, "startPeriod": 30,
                },
                "logConfiguration": log_opts("agent-backend"),
            },
        ],
    )
    td_arn = resp["taskDefinition"]["taskDefinitionArn"]
    print(f"  ✅ Task definition: {td_arn}")
    return td_arn


# ── ALB + Service ────────────────────────────────────────────────────────────

def ensure_alb(vpc_id, subnet_ids, sg_id):
    """Create ALB with two target groups: /api/* → backend:8000, default → gaming:8080."""
    alb_name = "nexus-gaming-alb"

    # ALB security group — allow 80 from anywhere
    alb_sg_name = "nexus-gaming-alb-sg"
    sgs = ec2.describe_security_groups(Filters=[
        {"Name": "group-name", "Values": [alb_sg_name]},
        {"Name": "vpc-id", "Values": [vpc_id]},
    ])
    if sgs["SecurityGroups"]:
        alb_sg = sgs["SecurityGroups"][0]["GroupId"]
    else:
        resp = ec2.create_security_group(GroupName=alb_sg_name, Description="Nexus ALB", VpcId=vpc_id)
        alb_sg = resp["GroupId"]
        ec2.authorize_security_group_ingress(
            GroupId=alb_sg,
            IpPermissions=[{"IpProtocol": "tcp", "FromPort": 80, "ToPort": 80, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}],
        )

    # Allow ALB → ECS tasks
    try:
        ec2.authorize_security_group_ingress(
            GroupId=sg_id,
            IpPermissions=[
                {"IpProtocol": "tcp", "FromPort": 8000, "ToPort": 8000, "UserIdGroupPairs": [{"GroupId": alb_sg}]},
                {"IpProtocol": "tcp", "FromPort": 8080, "ToPort": 8080, "UserIdGroupPairs": [{"GroupId": alb_sg}]},
            ],
        )
    except Exception:
        pass  # already exists

    # ALB
    try:
        resp = elbv2.describe_load_balancers(Names=[alb_name])
        alb_arn = resp["LoadBalancers"][0]["LoadBalancerArn"]
        alb_dns = resp["LoadBalancers"][0]["DNSName"]
        print(f"  ALB exists: {alb_dns}")
    except Exception:
        resp = elbv2.create_load_balancer(
            Name=alb_name, Subnets=subnet_ids, SecurityGroups=[alb_sg],
            Scheme="internet-facing", Type="application",
        )
        alb_arn = resp["LoadBalancers"][0]["LoadBalancerArn"]
        alb_dns = resp["LoadBalancers"][0]["DNSName"]
        print(f"  ALB created: {alb_dns}")
        print("  Waiting for ALB to be active...")
        for _ in range(30):
            lb = elbv2.describe_load_balancers(LoadBalancerArns=[alb_arn])
            if lb["LoadBalancers"][0]["State"]["Code"] == "active":
                break
            time.sleep(10)

    # Target groups
    def ensure_tg(name, port):
        try:
            resp = elbv2.describe_target_groups(Names=[name])
            return resp["TargetGroups"][0]["TargetGroupArn"]
        except Exception:
            resp = elbv2.create_target_group(
                Name=name, Protocol="HTTP", Port=port, VpcId=vpc_id,
                TargetType="ip", HealthCheckPath="/health",
                HealthCheckIntervalSeconds=15, HealthyThresholdCount=2,
            )
            return resp["TargetGroups"][0]["TargetGroupArn"]

    backend_tg = ensure_tg("nexus-ecs-backend-tg", 8000)
    gaming_tg = ensure_tg("nexus-ecs-gaming-tg", 8080)

    # Listener
    listeners = elbv2.describe_listeners(LoadBalancerArn=alb_arn)
    if not listeners["Listeners"]:
        listener = elbv2.create_listener(
            LoadBalancerArn=alb_arn, Protocol="HTTP", Port=80,
            DefaultActions=[{"Type": "forward", "TargetGroupArn": gaming_tg}],
        )
        listener_arn = listener["Listeners"][0]["ListenerArn"]
    else:
        listener_arn = listeners["Listeners"][0]["ListenerArn"]

    # Path rule: /api/* → backend
    rules = elbv2.describe_rules(ListenerArn=listener_arn)
    api_rule_exists = any(
        any(c.get("Field") == "path-pattern" and "/api/*" in c.get("Values", [])
            for c in r.get("Conditions", []))
        for r in rules["Rules"]
    )
    if not api_rule_exists:
        elbv2.create_rule(
            ListenerArn=listener_arn, Priority=10,
            Conditions=[{"Field": "path-pattern", "Values": ["/api/*"]}],
            Actions=[{"Type": "forward", "TargetGroupArn": backend_tg}],
        )
        # Also route /health to backend
        elbv2.create_rule(
            ListenerArn=listener_arn, Priority=20,
            Conditions=[{"Field": "path-pattern", "Values": ["/health"]}],
            Actions=[{"Type": "forward", "TargetGroupArn": backend_tg}],
        )
        print("  ✅ ALB rules: /api/* → backend, default → gaming-api")

    return alb_arn, alb_dns, backend_tg, gaming_tg


def create_or_update_service(cluster_arn, td_arn, subnet_ids, sg_id, backend_tg, gaming_tg):
    """Create or update the ECS service with both load balancer targets."""
    try:
        resp = ecs.describe_services(cluster=cluster_arn, services=[SERVICE_NAME])
        active = [s for s in resp["services"] if s["status"] == "ACTIVE"]
        if active:
            ecs.update_service(
                cluster=cluster_arn, service=SERVICE_NAME,
                taskDefinition=td_arn, forceNewDeployment=True,
            )
            print("  ✅ Service updated with new task definition")
            return
    except Exception:
        pass

    ecs.create_service(
        cluster=cluster_arn,
        serviceName=SERVICE_NAME,
        taskDefinition=td_arn,
        desiredCount=1,
        launchType="FARGATE",
        networkConfiguration={
            "awsvpcConfiguration": {
                "subnets": subnet_ids[:2],
                "securityGroups": [sg_id],
                "assignPublicIp": "ENABLED",
            }
        },
        loadBalancers=[
            {"targetGroupArn": backend_tg, "containerName": "agent-backend", "containerPort": 8000},
            {"targetGroupArn": gaming_tg, "containerName": "gaming-api", "containerPort": 8080},
        ],
        healthCheckGracePeriodSeconds=120,
    )
    print("  ✅ Service created")


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("🎮 Nexus Gaming — Backend ECS Deployment")
    print("=" * 60)

    print("\n1. ECR Login")
    ecr_login()

    print("\n2. Build & Push Images")
    gaming_image = build_and_push("nexus-gaming-api", os.path.join(PROJECT_ROOT, "gaming-api"))
    backend_image = build_and_push("nexus-agent-backend", os.path.join(PROJECT_ROOT, "agent-backend"))

    print("\n3. Log Group")
    ensure_log_group()
    print(f"  ✅ {LOG_GROUP}")

    print("\n4. ECS Cluster")
    cluster_arn = ensure_cluster()
    print(f"  ✅ {CLUSTER_NAME}")

    print("\n5. IAM Roles")
    exec_role = ensure_execution_role()
    task_role = ensure_task_role()
    print(f"  ✅ Execution: {exec_role.split('/')[-1]}")
    print(f"  ✅ Task:      {task_role.split('/')[-1]}")

    print("\n6. Task Definition")
    td_arn = register_task(gaming_image, backend_image, exec_role, task_role)

    print("\n7. VPC + Security Groups")
    vpc_id, subnet_ids, sg_id = get_vpc_info()
    print(f"  ✅ VPC: {vpc_id}, Subnets: {subnet_ids[:2]}")

    print("\n8. ALB + Target Groups")
    alb_arn, alb_dns, backend_tg, gaming_tg = ensure_alb(vpc_id, subnet_ids, sg_id)

    print("\n9. ECS Service")
    create_or_update_service(cluster_arn, td_arn, subnet_ids, sg_id, backend_tg, gaming_tg)

    # Save deployment info
    deploy = {
        "cluster": CLUSTER_NAME,
        "service": SERVICE_NAME,
        "alb_dns": alb_dns,
        "backend_url": f"http://{alb_dns}/api",
        "gaming_api_url": f"http://{alb_dns}",
        "gaming_image": gaming_image,
        "backend_image": backend_image,
        "task_definition": td_arn,
    }
    with open(os.path.join(os.path.dirname(__file__), "backend_ecs_deploy.json"), "w") as f:
        json.dump(deploy, f, indent=2)

    print(f"\n{'=' * 60}")
    print(f"✅ Backend deployed to ECS Fargate!")
    print(f"   ALB:         http://{alb_dns}")
    print(f"   Backend API: http://{alb_dns}/api/health")
    print(f"   Gaming API:  http://{alb_dns}/health")
    print(f"   Cluster:     {CLUSTER_NAME}")
    print(f"   Service:     {SERVICE_NAME}")
    print(f"\n   Next: Update CloudFront /api/* origin to point to {alb_dns}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
