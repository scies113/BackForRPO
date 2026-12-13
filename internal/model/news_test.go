package model

import (
	"reflect"
	"testing"
)

func TestStringSlice_ValueAndScan(t *testing.T) {
	var empty StringSlice
	v, err := empty.Value()
	if err != nil || v != "[]" {
		t.Fatalf("пустой StringSlice должен сериализоваться в '[]', получено %v (%v)", v, err)
	}

	in := StringSlice{"Arsenal", "Chelsea"}
	v, err = in.Value()
	if err != nil || v != `["Arsenal","Chelsea"]` {
		t.Fatalf("неожиданная сериализация: %v (%v)", v, err)
	}

	var out StringSlice
	if err := out.Scan([]byte(`["Liverpool","Man City"]`)); err != nil {
		t.Fatalf("Scan([]byte): %v", err)
	}
	if !reflect.DeepEqual(out, StringSlice{"Liverpool", "Man City"}) {
		t.Errorf("Scan исказил данные: %v", out)
	}

	if err := out.Scan(`["Arsenal"]`); err != nil {
		t.Fatalf("Scan(string): %v", err)
	}
	if !reflect.DeepEqual(out, StringSlice{"Arsenal"}) {
		t.Errorf("Scan(string) исказил данные: %v", out)
	}

	if err := out.Scan(nil); err != nil || len(out) != 0 {
		t.Errorf("Scan(nil) должен вернуть пустой срез: %v (%v)", out, err)
	}
}
