import time
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .route_planner import plan_route


class RouteView(APIView):
    """
    POST /api/route/
    Body: {"start": "New York, NY", "finish": "Los Angeles, CA"}

    Returns optimal fuel stops, map URL, and total fuel cost.
    """

    def post(self, request):
        start = request.data.get("start", "").strip()
        finish = request.data.get("finish", "").strip()

        if not start or not finish:
            return Response(
                {"error": "Both 'start' and 'finish' fields are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        t0 = time.perf_counter()
        try:
            result = plan_route(start, finish)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response(
                {"error": f"Routing error: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        result["processing_time_ms"] = elapsed_ms
        return Response(result, status=status.HTTP_200_OK)

    def get(self, request):
        return Response(
            {
                "endpoint": "POST /api/route/",
                "description": "Find optimal fuel stops between two US locations.",
                "body": {"start": "string", "finish": "string"},
                "example": {"start": "Chicago, IL", "finish": "Denver, CO"},
            }
        )
