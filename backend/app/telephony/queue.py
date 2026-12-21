from uuid import UUID

RESERVE = """
if redis.call('EXISTS',KEYS[6])~=1 then return 0 end
local t=redis.call('TIME')
local now=t[1]*1000+math.floor(t[2]/1000)
for i=1,2 do redis.call('ZREMRANGEBYSCORE',KEYS[i],'-inf',now) end
if redis.call('ZSCORE',KEYS[1],ARGV[1]) then return 2 end
if redis.call('ZCARD',KEYS[1])>=tonumber(ARGV[3]) or redis.call('ZCARD',KEYS[2])>=tonumber(ARGV[4]) then return 0 end
if ARGV[7]=='1' then
    for i=3,5 do
        local window=i==5 and 1000 or 3600000
        redis.call('ZREMRANGEBYSCORE',KEYS[i],'-inf',now-window)
    end
    if redis.call('ZCARD',KEYS[3])>=tonumber(ARGV[5]) or redis.call('ZCARD',KEYS[4])>=tonumber(ARGV[6])
        or redis.call('ZCARD',KEYS[5])>=tonumber(ARGV[8]) then return 0 end
    for i=3,5 do
        redis.call('ZADD',KEYS[i],now,ARGV[1])
        redis.call('PEXPIRE',KEYS[i],i==5 and 2000 or 3601000)
    end
end
for i=1,2 do
    redis.call('ZADD',KEYS[i],now+tonumber(ARGV[2]),ARGV[1])
    redis.call('PEXPIRE',KEYS[i],tonumber(ARGV[2])+1000)
end
return 1
"""
POP = """
local t=redis.call('TIME')
local now=t[1]*1000+math.floor(t[2]/1000)
local item=redis.call('ZRANGEBYSCORE',KEYS[1],'-inf',now,'LIMIT',0,1)[1]
if item then redis.call('ZREM',KEYS[1],item) end
return item
"""
UNLOCK = """
if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end
return 0
"""


class CallQueue:
    def __init__(self, redis, namespace, config):
        self.redis, self.config, self.base = redis, config, f"{namespace}:phone"

    @property
    def pending(self):
        return self.base + ":due"

    def keys(self, org):
        return (self.base + ":active", f"{self.base}:active:{org}", f"{self.base}:hour:{org}",
                self.base + ":hour:provider", self.base + ":second:provider")

    def member(self, org, call):
        return f"{org}:{call}"

    async def reserve(self, org, call, direction):
        config = self.config
        return await self.redis.eval(RESERVE, 6, *self.keys(org), self.base + ":restored", self.member(org, call),
                                     (config.call_seconds + 25) * 1000, config.global_active,
                                     config.org_active, config.org_attempts_hour, config.provider_attempts_hour,
                                     "1" if direction == "outbound" else "0", config.provider_attempts_second)

    async def schedule(self, org, call, at):
        if at:
            await self.redis.zadd(self.pending, {self.member(org, call): at.timestamp() * 1000})

    async def release(self, org, call):
        member = self.member(org, call)
        async with self.redis.pipeline(transaction=True) as batch:
            for key in (*self.keys(org)[:2], self.pending):
                batch.zrem(key, member)
            await batch.execute()

    async def pop(self):
        raw = await self.redis.eval(POP, 1, self.pending)
        return tuple(UUID(part) for part in raw.decode().split(":")) if raw else None
