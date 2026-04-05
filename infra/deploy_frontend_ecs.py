"""
Deploy frontend to ECS Fargate (Nginx container serving the React build).
Creates: ECR repo, pushes image, ECS task definition, service, and ALB.
"""

import boto3
import json
import time
import subprocess
import os

REGION = "us-east-1"
CLUSTER_NAME = "nexus-gaming-cluster"
SERVICE_NAME = "nexus-gaming-frontend"
REPO_NAME = "nexus-gaming-frontend"
CONTAINER_PORT = 80
BACKEND_HOST = "172.31.43.221"

ecs = boto3.client("ecs", region_name=REGION)
ecr = boto3.client("ecr", region_name=REGION)
ec2 = boto3.client("ec2", region_name=REGION)
elbv2 = boto3.client("elbv2", region_name=REGION)
iam = boto3.client("iam", region_name=REGION)
sts = boto3.client("sts", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)

account_id = sts.get_caller_identity()["Account"]
ecr_uri = f"{account_id}.dkr.ecr.{REGION}.amazonaws.com"


def get_or_create_ecr_repo():
    try:
        resp = ecr.describe_repositories(repositoryNames=[REPO_NAME])
        uri = resp["repositories"][0]["repositoryUri"]
        print(f"  ECR repo exists: {uri}")
    except ecr.exceptions.RepositoryNotFoundException:
        resp = ecr.create_repository(repositoryName=REPO_NAME)
        uri = resp["repository"]["repositoryUri"]
        print(f"  ECR repo created: {uri}")
    return uri


def build_and_push(repo_uri):
    frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
    tag = f"{repo_uri}:latest"

    print("  Building Docker image...")
    subprocess.run(["docker", "build", "-t", tag, frontend_dir], check=True)

    print("  Logging into ECR...")
    token = ecr.get_authorization_token()
    auth = token["authorizationData"][0]
    import base64
    user, pw = base64.b64decode(auth["authorizationToken"]).decode().split(":")
    subprocess.run(
        ["docker", "login", "--username", user, "--password-stdin", auth["proxyEndpoint"]],
        input=pw.encode(), check=True,
    )

    print("  Pushing image...")
    subprocess.run(["docker", "push", tag], check=True)
    print(f"  ✅ Image pushed: {tag}")
    return tag


def get_or_create_cluster():
    try:
        resp = ecs.describe_clusters(clusters=[CLUSTER_NAME])
        for c in resp["clusters"]:
            if c["status"] == "ACTIVE":
                print(f"  Cluster exists: {CLUSTER_NAME}")
                return c["clusterArn"]
    except Exception:
        pass
    resp = ecs.create_cluster(clusterName=CLUSTER_NAME)
    print(f"  Cluster created: {CLUSTER_NAME}")
    return resp["cluster"]["clusterArn"]


def get_or_create_execution_role():
    role_name = "ecsTaskExecutionRole"
    try:
        role = iam.get_role(RoleName=role_name)
        return role["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(
            RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps({
                "Version": "2012-10-17",
                "Statement": [{"Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}]
            }),
        )
        iam.attach_role_policy(RoleName=role_name, PolicyArn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy")
        return role["Role"]["Arn"]


def create_task_definition(image_tag, exec_role_arn):
    log_group = f"/ecs/{SERVICE_NAME}"
    try:
        logs.create_log_group(logGroupName=log_group)
    except logs.exceptions.ResourceAlreadyExistsException:
        pass

    resp = ecs.register_task_definition(
        family=SERVICE_NAME,
        networkMode="awsvpc",
        requiresCompatibilities=["FARGATE"],
        cpu="256",
        memory="512",
        executionRoleArn=exec_role_arn,
        containerDefinitions=[
            {
                "name": "frontend",
                "image": image_tag,
                "portMappings": [{"containerPort": CONTAINER_PORT, "protocol": "tcp"}],
                "environment": [{"name": "BACKEND_HOST", "value": BACKEND_HOST}],
                "logConfiguration": {
                    "logDriver": "awslogs",
                    "options": {
                        "awslogs-group": log_group,
                        "awslogs-region": REGION,
                        "awslogs-stream-prefix": "frontend",
                    },
                },
                "healthCheck": {
                    "command": ["CMD-SHELL", "wget -qO- http://localhost/health || exit 1"],
                    "interval": 30, "timeout": 5, "retries": 3, "startPeriod": 10,
                },
            }
        ],
    )
    td_arn = resp["taskDefinition"]["taskDefinitionArn"]
    print(f"  Task definition: {td_arn}")
    return td_arn


def get_vpc_info():
    instances = ec2.describe_instances(Filters=[{"Name": "private-ip-address", "Values": [BACKEND_HOST]}])
    inst = instances["Reservations"][0]["Instances"][0]
    vpc_id = inst["VpcId"]
    subnet_id = inst["SubnetId"]
    sg_id = inst["SecurityGroups"][0]["GroupId"]

    # Get a second subnet in a different AZ for ALB
    subnets = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])
    subnet_ids = []
    azs_seen = set()
    for s in subnets["Subnets"]:
        if s["AvailabilityZone"] not in azs_seen:
            subnet_ids.append(s["SubnetId"])
            azs_seen.add(s["AvailabilityZone"])
        if len(subnet_ids) >= 2:
            break

    return vpc_id, subnet_ids, sg_id


def create_alb_and_service(cluster_arn, td_arn, vpc_id, subnet_ids, sg_id):
    alb_name = "nexus-fe-alb"
    tg_name = "nexus-fe-tg"

    # Check existing
    try:
        resp = elbv2.describe_load_balancers(Names=[alb_name])
        alb_arn = resp["LoadBalancers"][0]["LoadBalancerArn"]
        alb_dns = resp["LoadBalancers"][0]["DNSName"]
        print(f"  ALB exists: {alb_dns}")
    except Exception:
        resp = elbv2.create_load_balancer(
            Name=alb_name, Subnets=subnet_ids, SecurityGroups=[sg_id],
            Scheme="internet-facing", Type="application",
        )
        alb_arn = resp["LoadBalancers"][0]["LoadBalancerArn"]
        alb_dns = resp["LoadBalancers"][0]["DNSName"]
        print(f"  ALB created: {alb_dns}")

        # Wait for ALB
        for _ in range(30):
            lb = elbv2.describe_load_balancers(LoadBalancerArns=[alb_arn])
            if lb["LoadBalancers"][0]["State"]["Code"] == "active":
                break
            time.sleep(10)

    # Target group
    try:
        resp = elbv2.describe_target_groups(Names=[tg_name])
        tg_arn = resp["TargetGroups"][0]["TargetGroupArn"]
    except Exception:
        resp = elbv2.create_target_group(
            Name=tg_name, Protocol="HTTP", Port=80, VpcId=vpc_id,
            TargetType="ip", HealthCheckPath="/health",
        )
        tg_arn = resp["TargetGroups"][0]["TargetGroupArn"]

    # Listener
    listeners = elbv2.describe_listeners(LoadBalancerArn=alb_arn)
    if not listeners["Listeners"]:
        elbv2.create_listener(
            LoadBalancerArn=alb_arn, Protocol="HTTP", Port=80,
            DefaultActions=[{"Type": "forward", "TargetGroupArn": tg_arn}],
        )

    # ECS Service
    try:
        ecs.describe_services(cluster=cluster_arn, services=[SERVICE_NAME])
        ecs.update_service(
            cluster=cluster_arn, service=SERVICE_NAME, taskDefinition=td_arn,
            forceNewDeployment=True,
        )
        print(f"  Service updated")
    except Exception:
        ecs.create_service(
            cluster=cluster_arn, serviceName=SERVICE_NAME, taskDefinition=td_arn,
            desiredCount=1, launchType="FARGATE",
            networkConfiguration={
                "awsvpcConfiguration": {
                    "subnets": subnet_ids[:1], "securityGroups": [sg_id],
                    "assignPublicIp": "ENABLED",
                }
            },
            loadBalancers=[{
                "targetGroupArn": tg_arn, "containerName": "frontend", "containerPort": 80,
            }],
            healthCheckGracePeriodSeconds=60,
        )
        print(f"  Service created")

    return alb_dns


def main():
    print("=" * 60)
    print("🎮 Nexus Gaming — Frontend ECS Deployment")
    print("=" * 60)

    print("\n1. ECR Repository")
    repo_uri = get_or_create_ecr_repo()

    print("\n2. Build & Push Docker Image")
    image_tag = build_and_push(repo_uri)

    print("\n3. ECS Cluster")
    cluster_arn = get_or_create_cluster()

    print("\n4. IAM Execution Role")
    exec_role = get_or_create_execution_role()

    print("\n5. Task Definition")
    td_arn = create_task_definition(image_tag, exec_role)

    print("\n6. VPC Info")
    vpc_id, subnet_ids, sg_id = get_vpc_info()
    print(f"  VPC: {vpc_id}, Subnets: {subnet_ids[:2]}")

    print("\n7. ALB + ECS Service")
    alb_dns = create_alb_and_service(cluster_arn, td_arn, vpc_id, subnet_ids, sg_id)

    deploy_info = {
        "cluster": CLUSTER_NAME,
        "service": SERVICE_NAME,
        "alb_dns": alb_dns,
        "url": f"http://{alb_dns}",
        "ecr_repo": repo_uri,
        "image": image_tag,
    }
    with open(os.path.join(os.path.dirname(__file__), "frontend_ecs_deploy.json"), "w") as f:
        json.dump(deploy_info, f, indent=2)

    print(f"\n{'=' * 60}")
    print(f"✅ ECS deployment ready!")
    print(f"   ALB: http://{alb_dns}")
    print(f"   ECS: {CLUSTER_NAME}/{SERVICE_NAME}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
