import http from "k6/http";
import { check } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";

// ~60 запросов в секунду в течение минуты: заметно выше порога алерта (20 rps).
export const options = {
  scenarios: {
    burst: {
      executor: "constant-arrival-rate",
      rate: 60,
      timeUnit: "1s",
      duration: "1m",
      preAllocatedVUs: 20,
      maxVUs: 100,
    },
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/messages`);
  check(res, { "status 200": (r) => r.status === 200 });
}
