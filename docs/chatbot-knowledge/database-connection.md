---
title: App cannot connect to its database
domain: database
---
- `connection refused`: the database is not running yet, or the port is wrong. PostgreSQL uses 5432, MySQL 3306, MongoDB 27017 and Redis 6379.
- `could not translate host name` or `no such host`: the host is wrong. In Docker Compose it is the name of the service, such as `postgres`. In Kubernetes it is the name of the Service. It is never `localhost`, because that is the container of the app itself.
- `password authentication failed`: the user or password differs from the one the database was created with. Changing the variable later does not change the password in an existing volume.
- `relation does not exist`: the migrations have not run.
