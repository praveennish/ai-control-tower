package httpapi

import (
	"encoding/json"
	"net/http"
	"strconv"
)

// apiError is one row of the contract's error table.
type apiError struct {
	status  int
	errType string
	code    string
}

// The contract's error codes (api/openapi/consumer-v1.yaml, components.schemas.Error).
var (
	errInvalidRequest        = apiError{http.StatusBadRequest, "invalid_request_error", "invalid_request"}
	errInvalidAPIKey         = apiError{http.StatusUnauthorized, "authentication_error", "invalid_api_key"}
	errAssetSuspended        = apiError{http.StatusForbidden, "permission_error", "asset_suspended"}
	errModelNotFound         = apiError{http.StatusNotFound, "not_found_error", "model_not_found"}
	errSpendCapExceeded      = apiError{http.StatusTooManyRequests, "rate_limit_error", "spend_cap_exceeded"}
	errUpstream              = apiError{http.StatusBadGateway, "api_error", "upstream_error"}
	errGovernanceUnavailable = apiError{http.StatusServiceUnavailable, "governance_error", "governance_unavailable"}
	errUpstreamTimeout       = apiError{http.StatusGatewayTimeout, "api_error", "upstream_timeout"}
)

type errorBody struct {
	Error errorDetail `json:"error"`
}

type errorDetail struct {
	Message   string  `json:"message"`
	Type      string  `json:"type"`
	Code      string  `json:"code"`
	Param     *string `json:"param"`
	RequestID string  `json:"request_id"`
}

// writeError sends the contract's error envelope. Messages never contain secrets or prompt text.
func writeError(w http.ResponseWriter, rc *requestContext, e apiError, message, param string, retryAfter int) {
	rc.status, rc.code = e.status, e.code
	var p *string
	if param != "" {
		p = &param
	}
	if retryAfter > 0 {
		w.Header().Set("Retry-After", strconv.Itoa(retryAfter))
	}
	rc.setTiming(w)
	writeJSON(w, e.status, errorBody{Error: errorDetail{
		Message: message, Type: e.errType, Code: e.code, Param: p, RequestID: rc.id,
	}})
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}
