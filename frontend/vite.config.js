export default {
  server: { proxy: {
    "/health": "http://127.0.0.1:8000",
    "/decide": "http://127.0.0.1:8000"
  } }
};
