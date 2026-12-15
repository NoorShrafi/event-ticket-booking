# Event Ticket Booking System

A distributed event management and ticket booking system
developed for the Distributed Software Systems course (BSWE4123).

## 1. Project Overview

The system allows event organizers to manage events and seat
capacity. Attendees can browse events, reserve tickets, cancel
bookings, and receive asynchronous booking confirmation
notifications.

The project demonstrates distributed system concepts including
microservices, communication, concurrency, consistency,
replication, fault tolerance, and performance evaluation.

## 2. Technologies

| Technology | Purpose |
|------------|---------|
| Python 3.10 | Application development |
| FastAPI | REST API development |
| Pydantic | Data validation |
| PostgreSQL | Persistent data storage |
| SQLAlchemy | Database access |
| pg8000 | PostgreSQL driver |
| HTTPX | Synchronous service communication |
| Redis Streams | Asynchronous communication |
| Docker | Service containerization |
| Docker Compose | Container orchestration |
| Pytest | Automated testing |
| Swagger | API documentation |
| Git and GitHub | Version control |

## 3. System Architecture

The system consists of three stateless microservices:

- Events Service: Manages events, seat inventory, and atomic
  reservations.
- Booking Service: Manages bookings, cancellations, idempotency,
  recovery, and event publishing.
- Notification Service: Consumes booking events and stores
  confirmation notifications.

The services communicate using REST APIs and Redis Streams.
PostgreSQL provides persistent storage with service-owned tables.

## 4. Service Endpoints

| Service | Port | Swagger |
|---------|------|---------|
| Events Service | 8001 | http://localhost:8001/docs |
| Booking Service | 8002 | http://localhost:8002/docs |
| Notification Service | 8003 | http://localhost:8003/docs |

Additional replicas:

| Service | Port |
|---------|------|
| Events Replica | 8011 |
| Booking Replica | 8012 |

## 5. Distributed System Concepts

### Consistency

- Strong consistency for seat inventory.
- Atomic database transactions and row-level locking.
- Eventual consistency for asynchronous notifications.

### Concurrency and Idempotency

- Unique idempotency keys prevent duplicate bookings.
- Advisory locks coordinate concurrent booking operations.
- Stable booking IDs protect seat reservations and releases.
- Rejected reservation decisions protect against delayed requests.

### Fault Tolerance

- HTTP timeouts of 2 seconds.
- Up to two retries with exponential backoff.
- Transactional Outbox for reliable event publishing.
- Automatic recovery of incomplete booking operations.
- Redis pending-message recovery and notification deduplication.

### Replication

Optional Events and Booking replicas share persistent state
through PostgreSQL.

### Asynchronous Communication

Booking confirmation events are published to Redis Streams.
Notification consumers acknowledge valid messages after successful
database storage.

## 6. Prerequisites

- Python 3.10
- Git
- Docker Desktop or Docker Engine
- Docker Compose

## 7. Installation and Deployment

Clone the GitHub repository and enter the project directory.

Create a local environment file if one does not already exist:

```powershell
Copy-Item .env.example .env
```

Build and start the services:

```powershell
docker compose up --build -d
```

Check container status:

```powershell
docker compose ps
```

View service logs:

```powershell
docker compose logs
```

Stop the system:

```powershell
docker compose down
```

Persistent data is retained in Docker volumes.

## 8. Running Replicas

Start the system with the replication profile:

```powershell
docker compose --profile replication up --build -d
```

This starts seven containers, including two additional service
replicas.

## 9. Local Python Environment

Create a virtual environment:

```powershell
python -m venv .venv
```

Activate the environment on Windows:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install the dependencies:

```powershell
python -m pip install -r requirements-lock.txt
```

## 10. Testing

### Unit Tests

```powershell
python -m pytest tests/ -v
```

### Integration Tests

Start the Docker services before running:

```powershell
$env:RUN_INTEGRATION_TESTS = "1"
python -m pytest tests/test_integration.py -v
Remove-Item Env:RUN_INTEGRATION_TESTS
```

### Replication Tests

Start the replication profile before running:

```powershell
$env:RUN_REPLICATION_TESTS = "1"
python -m pytest tests/test_replication.py -v
Remove-Item Env:RUN_REPLICATION_TESTS
```

### Fault Tolerance Tests

Run these tests only in a dedicated test environment:

```powershell
$env:RUN_FAULT_TESTS = "1"
python -m pytest tests/test_fault_tolerance.py -v
Remove-Item Env:RUN_FAULT_TESTS
```

The fault tolerance tests temporarily stop selected Docker services
and verify recovery.

### Current Testing Status

- 108 isolated tests passed.
- 4 integration tests prepared.
- 4 replication tests prepared.
- 3 fault tolerance tests prepared.

Docker-based tests remain pending final execution.

## 11. Performance Evaluation

The benchmark measures:

- Average response time.
- p50 latency.
- p95 latency.
- Minimum and maximum response times.
- Request success rate.
- Throughput.

The planned evaluation uses 30 measured requests and three
concurrent workers per scenario.

| Scenario | Artificial delay |
|----------|------------------|
| Normal | 0 seconds |
| Degraded | 0.5 seconds |
| Timeout | 3 seconds |

Configure EVENTS_DELAY_SECONDS and recreate Events Service
before running each scenario.

Example benchmark command:

```powershell
python scripts/benchmark.py --requests 30 --workers 3 --scenario normal --output results/normal.json
```

Actual performance measurements will be recorded after Docker
deployment and final system testing.

## 12. Project Structure

```text
event-ticket-booking/
├── events_service/
├── booking_service/
├── notification_service/
├── database/
├── contracts/
├── tests/
├── scripts/
├── docs/
├── docker-compose.yml
├── requirements.txt
├── requirements-lock.txt
├── .dockerignore
├── .gitignore
├── .env.example
└── README.md
```

## 13. Limitations

- No authentication or authorization.
- No online payment processing.
- No graphical user interface.
- No external email or SMS integration.
- One unnumbered seat per booking.
- Synthetic user data only.
- Shared PostgreSQL and Redis instances remain single points
  of infrastructure failure.
- The system is designed as an academic prototype.

## 14. Team Responsibilities

| Team Member | Responsibility |
|-------------|----------------|
| Eman Sami | Events Service and database consistency |
| Noor | Booking Service and fault tolerance |
| Noor Ali | Notification Service, deployment and testing |

## 15. Documentation

Additional documentation is available in the contracts and docs
directories.
