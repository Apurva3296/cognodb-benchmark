from redis import Redis

r = Redis.from_url(
    "rediss://:xA3P8czDVBnL@r-6jissuruar.instance-74tg7zx8w.hc-7up0crkyn.ap-south-1.aws.f2e0a955bb84.cloud:57005",
    socket_timeout=10,
    decode_responses=True,
)

print(r.ping())