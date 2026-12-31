"""Read-only regional inventory. Redirect stdout to a private JSON file."""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys


def aws(region, service, command, *args):
    env = dict(os.environ, AWS_PROFILE=os.getenv("DEPLOY_PROFILE", "sandbox-admin"), AWS_RETRY_MODE="standard")
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        env.pop(key, None)
    result = subprocess.run(
        ["aws", "--profile", env["AWS_PROFILE"], "--region", region, "--output", "json",
         "--no-cli-pager", service, command, *args], capture_output=True, text=True, env=env)
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return json.loads(result.stdout)


def inventory(region):
    errors = {}
    def read(service, command, key, *args):
        try:
            return aws(region, service, command, *args)[key]
        except (RuntimeError, ValueError, KeyError) as exc:
            errors[" ".join((service, command, *args))] = str(exc)
            return []

    clusters = read("eks", "list-clusters", "clusters")
    repos = [r["repositoryName"] for r in read("ecr", "describe-repositories", "repositories")]
    quotas = {}
    for service in read("service-quotas", "list-services", "Services"):
        code = service["ServiceCode"]
        entries = quotas[code] = {}
        for command, label in [("list-aws-default-service-quotas", "default"),
                               ("list-service-quotas", "applied")]:
            for item in read("service-quotas", command, "Quotas", "--service-code", code):
                row = entries.setdefault(item["QuotaCode"], {"name": item["QuotaName"]})
                row[label] = item["Value"]
                if "UsageMetric" in item:
                    row["metric"] = item["UsageMetric"]
    return dict(region=region, clusters=clusters, repositories=repos, quotas=quotas, errors=errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery-region", default="us-east-1")
    parser.add_argument("--cluster", required=True)
    parser.add_argument("--repository", required=True)
    args = parser.parse_args()
    regions = aws(args.discovery_region, "ec2", "describe-regions")["Regions"]
    if not regions:
        raise RuntimeError("No enabled regions returned")
    partial = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for report in pool.map(inventory, sorted(r["RegionName"] for r in regions)):
            report["target_match"] = (args.cluster in report["clusters"] and
                                      args.repository in report["repositories"])
            partial |= bool(report["errors"])
            print(json.dumps(report), flush=True)
            print(report["region"], "target match:", report["target_match"],
                  "errors:", len(report["errors"]), file=sys.stderr)
    return 2 if partial else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        sys.exit(str(error))
