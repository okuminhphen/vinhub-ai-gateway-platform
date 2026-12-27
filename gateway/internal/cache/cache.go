// Package cache đọc và ghi cùng hash Redis với src/services/response_cache.py.
package cache

import (
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"regexp"
	"slices"
	"time"
	"unicode/utf8"

	"github.com/redis/go-redis/v9"

	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/fernet"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/runtimeconfig"
	"github.com/okuminhphen/vinhub-ai-gateway-platform/gateway/internal/trace"
)

const (
	maxEntryBytes    = 65536
	maxEntriesPerApp = 128
	hashTTL          = runtimeconfig.MaxTTLSeconds + 1
)

// Redis chỉ cần chạy ba script nguyên tử.
type Redis interface {
	Eval(ctx context.Context, script string, keys []string, args ...any) *redis.Cmd
}

// Cache lưu phản hồi đã mã hóa theo từng ứng dụng trong Redis.
type Cache struct {
	client  Redis
	prefix  string
	cipher  fernet.Key
	hmacKey []byte
	timeout time.Duration
	now     func() time.Time
}

// New trả nil khi thiếu cấu hình, để FastAPI tiếp tục phục vụ.
func New(client Redis, secret, environment string, timeout time.Duration) *Cache {
	key, ok := fernet.Parse(secret)
	if !ok || client == nil || timeout < 5*time.Millisecond || timeout > 500*time.Millisecond {
		return nil
	}
	mac := hmac.New(sha256.New, key[:])
	mac.Write([]byte("p135/f01/cache-key/v1"))
	return &Cache{client: client, prefix: "p135:f01:response:v1:" + environment + ":", cipher: key, hmacKey: mac.Sum(nil), timeout: timeout, now: time.Now}
}

// Response chỉ chứa kết quả đã lọc và metadata cần cho trace hit.
type Response struct {
	Answer          string                `json:"answer"`
	SourceRequestID string                `json:"source_request_id"`
	Routing         trace.Routing         `json:"routing"`
	Classification  *trace.Classification `json:"classification"`
}

var identifier = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$`)

var routingReasons = []string{
	"Hard reasoning task; quality-first policy", "Difficulty-based routing", "Policy default for uncertain prompt",
	"Model specified by caller", "Small LLM classification", "Low classifier confidence; policy safe route",
	"IRT router v3", "Tool loop; same model", "Single eligible model (IRT bypassed)", "IRT router unavailable; default model",
	"Dynamic Jev smart routing", "Single eligible model (Jev bypassed)", "Deterministic policy fallback",
}

// valid kiểm tra metadata trước khi đưa vào trace F04 như CachedResponse của Python.
func (entry *Response) valid(available []string) bool {
	r := entry.Routing
	if entry.Answer == "" || !identifier.MatchString(entry.SourceRequestID) || !identifier.MatchString(r.SelectedModel) ||
		!identifier.MatchString(r.PolicyVersion) || r.ActualModel == nil || !identifier.MatchString(*r.ActualModel) ||
		!slices.Contains(available, *r.ActualModel) || r.DifficultySource != nil && *r.DifficultySource != "explicit" {
		return false
	}
	for _, id := range r.FallbackModels {
		if !identifier.MatchString(id) {
			return false
		}
	}
	if cl := entry.Classification; cl != nil {
		if !identifier.MatchString(cl.TaskType) || !slices.Contains([]string{"easy", "medium", "hard"}, cl.Difficulty) ||
			cl.Confidence != nil && (*cl.Confidence < 0 || *cl.Confidence > 1) {
			return false
		}
	}
	return slices.Contains(routingReasons, r.Reason)
}

// Lookup giữ thế hệ lúc đọc để một miss không ghi lại sau khi Admin xóa cache.
type Lookup struct {
	app, key, generation string
	ttl                  int
	Response             *Response
}

func (c *Cache) eval(ctx context.Context, app, script string, args ...any) (any, error) {
	call, cancel := context.WithTimeout(ctx, c.timeout)
	defer cancel()
	return c.client.Eval(call, script, []string{c.prefix + app}, args...).Result()
}

// Lookup loại mục hỏng bằng so sánh bản mã để không xóa nhầm mục mới.
func (c *Cache) Lookup(ctx context.Context, app, key string, ttl int, available []string) (*Lookup, error) {
	if key == "" || ttl < 1 || ttl > runtimeconfig.MaxTTLSeconds {
		return nil, errors.New("invalid cache parameters")
	}
	var id [16]byte
	rand.Read(id[:])
	id[6], id[8] = id[6]&15|64, id[8]&63|128
	result, err := c.eval(ctx, app, readScript, hex.EncodeToString(id[:]), key, hashTTL)
	pair, ok := result.([]any)
	if err != nil || !ok || len(pair) != 2 {
		return nil, errors.New("cache read failed")
	}
	generation, _ := pair[0].(string)
	if generation == "" {
		return nil, errors.New("missing generation")
	}
	l := &Lookup{app: app, key: key, generation: generation, ttl: ttl}
	if pair[1] == nil {
		return l, nil
	}
	token, ok := pair[1].(string)
	if !ok {
		return nil, errors.New("invalid cache value")
	}
	if len(token) <= maxEntryBytes {
		plain, valid := c.cipher.Open([]byte(token), c.now(), ttl)
		if valid && len(plain) > len(key) && plain[len(key)] == ':' && hmac.Equal(plain[:len(key)], []byte(key)) {
			var entry Response
			payload := plain[len(key)+1:]
			if utf8.Valid(payload) && json.Unmarshal(payload, &entry) == nil && entry.valid(available) {
				l.Response = &entry
				return l, nil
			}
		}
	}
	if _, err := c.eval(ctx, app, discardScript, key, token); err != nil {
		return nil, errors.New("cache discard failed")
	}
	return l, nil
}

// Write không thay đổi kết quả đã trả cho người gọi khi Redis lỗi hoặc kho đã đầy.
func (c *Cache) Write(ctx context.Context, l *Lookup, entry Response) bool {
	if len(entry.Answer) >= maxEntryBytes {
		return false
	}
	payload, err := compactJSON(entry)
	if err != nil || len(payload) >= maxEntryBytes {
		return false
	}
	token := c.cipher.Seal(append([]byte(l.key+":"), payload...), c.now())
	if token == "" || len(token) > maxEntryBytes {
		return false
	}
	result, err := c.eval(ctx, l.app, writeScript, l.generation, l.key, token, l.ttl, maxEntriesPerApp, hashTTL)
	return err == nil && result == int64(1)
}

// Giữ nguyên các script của RedisCacheStore trong src/services/response_cache.py.
const readScript = `
local generation = redis.call('HGET', KEYS[1], '@generation')
if not generation then
    generation = ARGV[1]
    redis.call('HSET', KEYS[1], '@generation', generation)
    redis.call('EXPIRE', KEYS[1], ARGV[3])
end
return {generation, redis.call('HGET', KEYS[1], ARGV[2])}
`

const writeScript = `
if redis.call('HGET', KEYS[1], '@generation') ~= ARGV[1] then return 0 end
if redis.call('HEXISTS', KEYS[1], ARGV[2]) == 1
    or redis.call('HLEN', KEYS[1]) >= tonumber(ARGV[5]) + 1 then return 0 end
redis.call('HSET', KEYS[1], ARGV[2], ARGV[3])
local expiry = redis.pcall('HEXPIRE', KEYS[1], ARGV[4], 'FIELDS', 1, ARGV[2])
if expiry.err then
    redis.call('HDEL', KEYS[1], ARGV[2])
    return expiry
end
redis.call('EXPIRE', KEYS[1], ARGV[6])
return 1
`

const discardScript = `
if redis.call('HGET', KEYS[1], ARGV[1]) == ARGV[2] then
    return redis.call('HDEL', KEYS[1], ARGV[1])
end
return 0
`
