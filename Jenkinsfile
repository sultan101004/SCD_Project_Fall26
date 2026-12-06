pipeline {
    agent any

    options {
        skipDefaultCheckout()
        disableConcurrentBuilds()
        timeout(time: 35, unit: 'MINUTES')
        timestamps()
    }

    triggers {
        pollSCM('H/2 * * * *')
        cron('H 2 * * *')
    }

    parameters {
        string(name: 'VERIFY_URL', defaultValue: '', trim: true,
               description: 'Optional gateway URL for a verification-only run. Leave blank to release main.')
    }

    environment {
        REGISTRY = 'ghcr.io'
        IMAGE_PREFIX = 'ghcr.io/sultan101004/scd_project_fall26'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.RELEASE_SHA = sh(script: 'git rev-parse HEAD', returnStdout: true).trim()
                    if (!params.VERIFY_URL) {
                        sh 'git fetch origin main && git merge-base --is-ancestor "$RELEASE_SHA" FETCH_HEAD'
                    }
                }
            }
        }
        stage('Verify running gateway') {
            when { expression { return params.VERIFY_URL as boolean } }
            steps {
                sh 'python3 .github/scripts/smoke_validate.py "$VERIFY_URL"'
            }
        }
        stage('Nightly cluster retrieval gate') {
            when {
                allOf {
                    triggeredBy 'TimerTrigger'
                    expression { return !params.VERIFY_URL }
                }
            }
            steps {
                withCredentials([file(credentialsId: 'idea-validator-kubeconfig', variable: 'KUBECONFIG')]) {
                    sh '''
                        set -eu
                        image=$(kubectl -n idea-validator get cronjob scout -o jsonpath='{.spec.jobTemplate.spec.containers[0].image}')
                        scripts/cluster-eval.sh "$image"
                    '''
                }
            }
        }
        stage('Build and verify') {
            when {
                allOf {
                    not { triggeredBy 'TimerTrigger' }
                    expression { return !params.VERIFY_URL }
                }
            }
            steps {
                sh '''
                    set -eu
                    export COMPOSE_PROJECT_NAME=idea-jenkins-$BUILD_NUMBER
                    export VALIDATE_PORT=18093
                    trap 'docker compose down --volumes' EXIT
                    docker compose --profile '*' build
                    docker compose up -d --no-build --wait --wait-timeout 120
                    docker compose run --rm scout --from-snapshot /app/data/cards-snapshot.jsonl
                    docker compose run --rm --entrypoint python scout -m eval.retrieval.evaluate \
                        --knowledge-url http://knowledge:8000 --output /tmp/retrieval.json
                    python3 .github/scripts/smoke_validate.py http://127.0.0.1:$VALIDATE_PORT
                    scripts/scan-images.sh
                '''
            }
        }
        stage('Publish commit images') {
            when {
                allOf {
                    not { triggeredBy 'TimerTrigger' }
                    expression { return !params.VERIFY_URL }
                }
            }
            steps {
                withCredentials([usernamePassword(
                    credentialsId: 'idea-validator-registry', usernameVariable: 'REGISTRY_USER', passwordVariable: 'REGISTRY_TOKEN'
                )]) {
                    sh '''
                        set -eu
                        DOCKER_CONFIG=$(mktemp -d)
                        export DOCKER_CONFIG
                        trap 'rm -rf "$DOCKER_CONFIG"' EXIT
                        set +x
                        printf '%s' "$REGISTRY_TOKEN" | docker login "$REGISTRY" --username "$REGISTRY_USER" --password-stdin
                        scripts/release-images.sh "$IMAGE_PREFIX" "$RELEASE_SHA"
                    '''
                }
            }
        }
        stage('Deploy and smoke test') {
            when {
                allOf {
                    not { triggeredBy 'TimerTrigger' }
                    expression { return !params.VERIFY_URL }
                }
            }
            steps {
                withCredentials([file(credentialsId: 'idea-validator-kubeconfig', variable: 'KUBECONFIG')]) {
                    sh 'scripts/cluster-deploy.sh "$IMAGE_PREFIX" "$RELEASE_SHA"'
                }
            }
        }
    }
}
