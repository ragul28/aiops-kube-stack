# Run the demo

From the project root with Python 3.11+, Make and Helm installed, run `make check`. This runs the tests, writes model.json and verifies the chart. Python uses only its standard library.

Run `make run` to retrain and listen on loopback. In another terminal run

```sh
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/predict -H 'Content-Type: application/json' -d '{"rps":100}'
```

Expect the same model ID in both responses and 7 workers in the second. Stop with Ctrl+C. If port 8080 is busy, stop the previous demo before retrying.

For a container test, start Docker, run `make image`, then run `docker run --rm --read-only -p 127.0.0.1:8080:8080 localhost/demand:demo`. Repeat the requests above. The image trains its own model during build.
