from modules.audit.infrastructure.correlation import correlation_scope


class CorrelationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with correlation_scope() as value:
            response = self.get_response(request)
            response["X-Correlation-ID"] = str(value)
            return response
