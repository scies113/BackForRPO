package ml

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"BackendFootball/internal/config"
)

// Бенчмарк измеряет то, что действительно меняется при переходе от
// «клиент создаётся на каждый вызов» к «один клиент с настроенным пулом».
//
// Уточнение по исходной версии: нулевой http.Client использует общий
// http.DefaultTransport, поэтому соединения переиспользовались и раньше.
// Разница проявляется под параллельной нагрузкой: у DefaultTransport
// MaxIdleConnsPerHost = 2, и при большем числе одновременных запросов
// соединения начинают открываться заново. Наш транспорт держит 20.
//
// Метрика tcp-conns/op — сколько TCP-соединений открыто на одну операцию.

func newCountingServer(b *testing.B) (*httptest.Server, *int64) {
	b.Helper()
	var conns int64
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Небольшая задержка имитирует работу модели и обеспечивает
		// одновременное присутствие запросов в пуле.
		time.Sleep(200 * time.Microsecond)
		_ = json.NewEncoder(w).Encode(predictResponse{HomeWinProb: 0.5, DrawProb: 0.3, AwayWinProb: 0.2})
	}))
	server.Config.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			atomic.AddInt64(&conns, 1)
		}
	}
	server.Start()
	return server, &conns
}

// BenchmarkPredict_PerRequestClient — исходный вариант: клиент на каждый вызов.
func BenchmarkPredict_PerRequestClient(b *testing.B) {
	server, conns := newCountingServer(b)
	defer server.Close()

	// Изолированный аналог DefaultTransport: не меняем глобальный пул тестов.
	transport := http.DefaultTransport.(*http.Transport).Clone()
	defer transport.CloseIdleConnections()
	base := NewHTTPClient(config.MLConfig{URL: server.URL, Timeout: 8 * time.Second})
	ctx := context.Background()

	b.ReportAllocs()
	b.SetParallelism(2)
	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			client := *base
			client.httpClient = &http.Client{Timeout: 8 * time.Second, Transport: transport}
			if _, err := client.Predict(ctx, "Arsenal", "Chelsea"); err != nil {
				b.Error(err)
				return
			}
		}
	})
	b.StopTimer()
	b.ReportMetric(float64(atomic.LoadInt64(conns))/float64(b.N), "tcp-conns/op")
}

// BenchmarkPredict_SharedClient — текущая реализация: один клиент, пул 20.
func BenchmarkPredict_SharedClient(b *testing.B) {
	server, conns := newCountingServer(b)
	defer server.Close()

	client := NewHTTPClient(config.MLConfig{URL: server.URL, Timeout: 8 * time.Second, Retries: 0})
	defer client.httpClient.CloseIdleConnections()
	ctx := context.Background()

	b.ReportAllocs()
	b.SetParallelism(2)
	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			if _, err := client.Predict(ctx, "Arsenal", "Chelsea"); err != nil {
				b.Error(err)
				return
			}
		}
	})
	b.StopTimer()
	b.ReportMetric(float64(atomic.LoadInt64(conns))/float64(b.N), "tcp-conns/op")
}
