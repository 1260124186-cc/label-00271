"""
accounts 视图 — 注册/登录/找回密码/用户管理/角色分配
包含 drf-spectacular 文档注解
"""
import logging

from django.contrib.auth import get_user_model
from django.utils import timezone
from drf_spectacular.utils import extend_schema, OpenApiExample, OpenApiResponse
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.audit.decorators import audit_log
from apps.audit.models import AuditLog
from apps.common.permissions import IsAdmin
from apps.common.response import error_response, success_response

from .models import PasswordResetToken
from .serializers import (
    CustomTokenObtainPairSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    UserRoleUpdateSerializer,
    UserSerializer,
)

User = get_user_model()
logger = logging.getLogger('apps')


# ============================================================
# 认证接口（无需鉴权）
# ============================================================

class LoginView(TokenObtainPairView):
    """POST /api/accounts/login/"""
    serializer_class = CustomTokenObtainPairSerializer
    permission_classes = [AllowAny]
    throttle_scope = 'login'

    @extend_schema(
        tags=['认证'],
        summary='JWT 登录',
        description=(
            '使用用户名和密码登录，返回 access 和 refresh token。\n\n'
            '**安全机制**：\n'
            '- 连续失败 5 次将锁定账户 30 分钟\n'
            '- 限流：5 次/分钟\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| username | string | 是 | 用户名 |\n'
            '| password | string | 是 | 密码 |\n\n'
            '**响应字段**（data 内）：\n'
            '| 字段 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| access | string | JWT Access Token（有效期 30 分钟） |\n'
            '| refresh | string | JWT Refresh Token（有效期 24 小时） |\n'
            '| user | object | 用户基本信息（id, username, role） |'
        ),
        examples=[
            OpenApiExample(
                '登录请求',
                value={'username': 'admin', 'password': 'YourPassword@123'},
                request_only=True,
            ),
            OpenApiExample(
                '登录成功（200）',
                value={
                    'code': 0, 'message': '登录成功',
                    'data': {
                        'access': 'eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...',
                        'refresh': 'eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...',
                        'user': {'id': 1, 'username': 'admin', 'role': 'admin'},
                    },
                    'request_id': 'a1b2c3d4-e5f6-7890-abcd-ef1234567890',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '用户名或密码错误（401）',
                value={
                    'code': 40101, 'message': '用户名或密码错误',
                    'data': None,
                    'request_id': 'a1b2c3d4-e5f6-7890-abcd-ef1234567890',
                },
                response_only=True, status_codes=['401'],
            ),
            OpenApiExample(
                '账户已锁定（401）',
                value={
                    'code': 40101, 'message': '账户已锁定，请 30 分钟后再试',
                    'data': None,
                    'request_id': 'a1b2c3d4-e5f6-7890-abcd-ef1234567890',
                },
                response_only=True, status_codes=['401'],
            ),
            OpenApiExample(
                '限流（429）',
                value={
                    'code': 42900, 'message': '请求过于频繁，请稍后再试',
                    'data': None,
                    'request_id': 'a1b2c3d4-e5f6-7890-abcd-ef1234567890',
                },
                response_only=True, status_codes=['429'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='登录成功，返回 JWT Token'),
            401: OpenApiResponse(description='认证失败（密码错误或账户锁定）'),
            429: OpenApiResponse(description='限流，请求过于频繁'),
        },
    )
    @audit_log('login_success', detail_func=lambda req, resp: f'user={req.data.get("username", "")}')
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except Exception as exc:
            # 登录失败单独记录审计（因为装饰器只在成功时触发）
            from apps.common.utils import get_client_ip
            AuditLog.objects.create(
                user=None,
                username=request.data.get('username', ''),
                ip_address=get_client_ip(request),
                action='login_failed',
                result='failure',
                detail=f'user={request.data.get("username", "")}',
                request_id=getattr(request, 'request_id', ''),
            )
            detail = getattr(exc, 'detail', None)
            msg = '用户名或密码错误'
            if detail:
                if isinstance(detail, dict):
                    errors = detail.get('non_field_errors', [])
                    if errors:
                        first = str(errors[0])
                        if '锁定' in first:
                            msg = first
                elif isinstance(detail, list):
                    first = str(detail[0])
                    if '锁定' in first:
                        msg = first
                elif isinstance(detail, str) and '锁定' in detail:
                    msg = detail
            return error_response(
                message=msg,
                code=40101,
                status_code=status.HTTP_401_UNAUTHORIZED,
                request_id=getattr(request, 'request_id', ''),
            )
        return success_response(
            data=serializer.validated_data,
            message='登录成功',
            request_id=getattr(request, 'request_id', ''),
        )


class RegisterView(generics.CreateAPIView):
    """POST /api/accounts/register/"""
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]

    @extend_schema(
        tags=['认证'],
        summary='用户注册',
        description=(
            '注册新用户，默认角色为 viewer。\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| username | string | 是 | 用户名（唯一，3-30字符） |\n'
            '| email | string | 是 | 邮箱（唯一） |\n'
            '| password | string | 是 | 密码（≥8位，不能纯数字/常见密码） |\n'
            '| password_confirm | string | 是 | 确认密码（必须与 password 一致） |\n\n'
            '**注意**：注册用户默认为 viewer 角色，无法自助提权。角色变更仅 admin 可操作。'
        ),
        examples=[
            OpenApiExample(
                '注册请求',
                value={
                    'username': 'newuser',
                    'email': 'user@example.com',
                    'password': 'Strong@Pass123',
                    'password_confirm': 'Strong@Pass123',
                },
                request_only=True,
            ),
            OpenApiExample(
                '注册成功（201）',
                value={
                    'code': 0, 'message': '注册成功',
                    'data': {'id': 2, 'username': 'newuser'},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['201'],
            ),
            OpenApiExample(
                '用户名已存在（400）',
                value={
                    'code': 40000, 'message': '请求错误',
                    'data': {'username': ['该用户名已被注册']},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
            OpenApiExample(
                '密码不符合要求（400）',
                value={
                    'code': 40000, 'message': '请求错误',
                    'data': {'password': ['密码长度至少为 8 个字符', '密码不能是常见密码']},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
            OpenApiExample(
                '两次密码不一致（400）',
                value={
                    'code': 40000, 'message': '请求错误',
                    'data': {'password_confirm': ['两次密码不一致']},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
        ],
        responses={
            201: OpenApiResponse(description='注册成功'),
            400: OpenApiResponse(description='参数校验失败'),
        },
    )
    @audit_log('register', detail_func=lambda req, resp: f'user={req.data.get("username", "")}')
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return success_response(
            data={'id': user.id, 'username': user.username},
            message='注册成功',
            status_code=status.HTTP_201_CREATED,
            request_id=getattr(request, 'request_id', ''),
        )


class PasswordResetRequestView(APIView):
    """POST /api/accounts/password-reset/request/ — 发送重置 token"""
    permission_classes = [AllowAny]
    throttle_scope = 'password_reset'

    @extend_schema(
        tags=['认证'],
        summary='密码重置请求',
        description=(
            '发送密码重置邮件。无论邮箱是否存在都返回相同响应（防枚举）。\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| email | string | 是 | 注册时使用的邮箱 |\n\n'
            '**限流**：3 次/小时'
        ),
        request=PasswordResetRequestSerializer,
        examples=[
            OpenApiExample(
                '请求示例',
                value={'email': 'user@example.com'},
                request_only=True,
            ),
            OpenApiExample(
                '响应（200）— 无论邮箱是否存在',
                value={
                    'code': 0, 'message': '如果该邮箱已注册，重置链接已发送',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='请求已处理（无论邮箱是否存在）'),
            429: OpenApiResponse(description='限流'),
        },
    )
    @audit_log('password_reset_request', detail_func=lambda req, resp: f'email={req.data.get("email", "")}')
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']

        try:
            user = User.objects.get(email=email, is_active=True)
            token_obj = PasswordResetToken.create_for_user(user)
            logger.info(f'密码重置 token 已生成 user_id={user.id}')
        except User.DoesNotExist:
            pass

        return success_response(
            message='如果该邮箱已注册，重置链接已发送',
            request_id=getattr(request, 'request_id', ''),
        )


class PasswordResetConfirmView(APIView):
    """POST /api/accounts/password-reset/confirm/ — 验证 token + 重置密码"""
    permission_classes = [AllowAny]
    throttle_scope = 'password_reset'

    @extend_schema(
        tags=['认证'],
        summary='密码重置确认',
        description=(
            '使用重置 token 设置新密码。\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| token | string | 是 | 邮件中收到的重置 token |\n'
            '| new_password | string | 是 | 新密码（≥8位） |\n'
            '| new_password_confirm | string | 是 | 确认新密码 |\n\n'
            '**安全机制**：Token 一次性使用，过期时间 30 分钟。'
        ),
        request=PasswordResetConfirmSerializer,
        examples=[
            OpenApiExample(
                '重置请求',
                value={
                    'token': 'abc123def456...',
                    'new_password': 'NewStrong@123456',
                    'new_password_confirm': 'NewStrong@123456',
                },
                request_only=True,
            ),
            OpenApiExample(
                '重置成功（200）',
                value={
                    'code': 0, 'message': '密码重置成功',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '无效 token（400）',
                value={
                    'code': 40001, 'message': '无效的重置链接',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
            OpenApiExample(
                'token 已过期或已使用（400）',
                value={
                    'code': 40002, 'message': '重置链接已过期或已使用',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='密码重置成功'),
            400: OpenApiResponse(description='token 无效或已过期'),
        },
    )
    @audit_log('password_reset_done')
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        token_str = serializer.validated_data['token']
        new_password = serializer.validated_data['new_password']

        try:
            token_obj = PasswordResetToken.objects.select_related('user').get(token=token_str)
        except PasswordResetToken.DoesNotExist:
            return error_response(message='无效的重置链接', code=40001, status_code=400,
                                  request_id=getattr(request, 'request_id', ''))

        if not token_obj.is_valid():
            return error_response(message='重置链接已过期或已使用', code=40002, status_code=400,
                                  request_id=getattr(request, 'request_id', ''))

        user = token_obj.user
        user.set_password(new_password)
        user.save(update_fields=['password'])

        token_obj.is_used = True
        token_obj.save(update_fields=['is_used'])

        AuditLog.objects.create(
            user=user, username=user.username,
            action='password_reset_done', result='success',
            request_id=getattr(request, 'request_id', ''),
        )

        return success_response(
            message='密码重置成功',
            request_id=getattr(request, 'request_id', ''),
        )


class TokenRefreshAPIView(TokenRefreshView):
    """POST /api/accounts/token/refresh/"""
    permission_classes = [AllowAny]

    @extend_schema(
        tags=['认证'],
        summary='刷新 Token',
        description=(
            '使用 refresh token 获取新的 access token。\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| refresh | string | 是 | 登录时返回的 refresh token |\n\n'
            '**响应字段**（data 内）：\n'
            '| 字段 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| access | string | 新的 JWT Access Token |'
        ),
        examples=[
            OpenApiExample(
                '刷新请求',
                value={'refresh': 'eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...'},
                request_only=True,
            ),
            OpenApiExample(
                '刷新成功（200）',
                value={'access': 'eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...'},
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                'refresh token 无效或已过期（401）',
                value={
                    'code': 40100, 'message': 'Token 无效或已过期',
                    'data': None,
                },
                response_only=True, status_codes=['401'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='刷新成功'),
            401: OpenApiResponse(description='refresh token 无效或已过期'),
        },
    )
    @audit_log('token_refresh')
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


# ============================================================
# 用户管理接口（需鉴权 + 权限）
# ============================================================

class UserListView(generics.ListAPIView):
    """GET /api/accounts/users/ — 用户列表（仅 admin）"""
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['用户管理'],
        summary='用户列表',
        description=(
            '获取所有用户列表，仅 admin 角色可访问。\n\n'
            '**响应字段**（data 数组内每个元素）：\n'
            '| 字段 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| id | int | 用户 ID |\n'
            '| username | string | 用户名 |\n'
            '| email | string | 邮箱 |\n'
            '| role | string | 角色（admin/manager/viewer） |\n'
            '| is_locked | bool | 是否被锁定 |\n'
            '| created_at | datetime | 创建时间 |'
        ),
        examples=[
            OpenApiExample(
                '用户列表（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': [
                        {'id': 1, 'username': 'admin', 'email': 'admin@example.com', 'role': 'admin', 'is_locked': False, 'created_at': '2025-01-01T00:00:00+08:00'},
                        {'id': 2, 'username': 'viewer1', 'email': 'viewer@example.com', 'role': 'viewer', 'is_locked': False, 'created_at': '2025-01-02T10:30:00+08:00'},
                    ],
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '权限不足（403）',
                value={
                    'code': 40300, 'message': '权限不足，禁止访问',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['403'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='用户列表'),
            401: OpenApiResponse(description='未认证'),
            403: OpenApiResponse(description='权限不足（非 admin）'),
        },
    )
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

    def get_queryset(self):
        return User.objects.all().order_by('-created_at')

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(qs, many=True)
        return success_response(
            data=serializer.data,
            request_id=getattr(request, 'request_id', ''),
        )


class UserDetailView(generics.RetrieveUpdateAPIView):
    """GET/PATCH /api/accounts/users/<id>/ — 用户详情/更新（仅 admin）"""
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, IsAdmin]
    queryset = User.objects.all()

    @extend_schema(
        tags=['用户管理'],
        summary='用户详情',
        description='获取指定用户的详细信息，仅 admin 可访问。',
        examples=[
            OpenApiExample(
                '用户详情（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {'id': 2, 'username': 'viewer1', 'email': 'viewer@example.com', 'role': 'viewer', 'is_locked': False, 'created_at': '2025-01-02T10:30:00+08:00'},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='用户详情'),
            404: OpenApiResponse(description='用户不存在'),
        },
    )
    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)

    @extend_schema(
        tags=['用户管理'],
        summary='更新用户信息',
        description=(
            '更新用户信息（部分更新），仅 admin 可操作。\n\n'
            '**可更新字段**：email, phone, is_locked\n\n'
            '**注意**：不能通过此接口修改角色，角色变更请使用 `/users/<id>/role/` 接口。'
        ),
        examples=[
            OpenApiExample(
                '更新请求',
                value={'email': 'newemail@example.com', 'phone': '13800138000'},
                request_only=True,
            ),
            OpenApiExample(
                '更新成功（200）',
                value={
                    'code': 0, 'message': '更新成功',
                    'data': {'id': 2, 'username': 'viewer1', 'email': 'newemail@example.com', 'role': 'viewer'},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='更新成功'),
            400: OpenApiResponse(description='参数校验失败'),
            403: OpenApiResponse(description='权限不足'),
            404: OpenApiResponse(description='用户不存在'),
        },
    )
    @audit_log('user_update')
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', True)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success_response(
            data=serializer.data,
            message='更新成功',
            request_id=getattr(request, 'request_id', ''),
        )


class UserRoleUpdateView(APIView):
    """PATCH /api/accounts/users/<id>/role/ — 角色变更（仅 admin）"""
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['用户管理'],
        summary='角色变更',
        description=(
            '变更指定用户的角色。仅 admin 可操作，且不能修改自己的角色。\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| role | string | 是 | 目标角色：`admin`、`manager`、`viewer` |\n\n'
            '**路径参数**：\n'
            '| 参数 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| pk | int | 目标用户 ID |'
        ),
        request=UserRoleUpdateSerializer,
        examples=[
            OpenApiExample(
                '变更为 manager',
                value={'role': 'manager'},
                request_only=True,
            ),
            OpenApiExample(
                '变更成功（200）',
                value={
                    'code': 0, 'message': '角色变更成功',
                    'data': {'id': 2, 'role': 'manager'},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '用户不存在（404）',
                value={
                    'code': 40400, 'message': '用户不存在',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['404'],
            ),
            OpenApiExample(
                '不能修改自己的角色（403）',
                value={
                    'code': 40301, 'message': '不能修改自己的角色',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['403'],
            ),
            OpenApiExample(
                '无效角色值（400）',
                value={
                    'code': 40000, 'message': '请求错误',
                    'data': {'role': ['"superadmin" 不是合法选项。']},
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='角色变更成功'),
            400: OpenApiResponse(description='无效角色值'),
            403: OpenApiResponse(description='不能修改自己的角色 / 权限不足'),
            404: OpenApiResponse(description='用户不存在'),
        },
    )
    @audit_log('role_change', detail_func=lambda req, resp: f'目标角色: {req.data.get("role")}')
    def patch(self, request, pk):
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            return error_response(message='用户不存在', code=40400, status_code=404,
                                  request_id=getattr(request, 'request_id', ''))

        if user.pk == request.user.pk:
            return error_response(message='不能修改自己的角色', code=40301, status_code=403,
                                  request_id=getattr(request, 'request_id', ''))

        serializer = UserRoleUpdateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user.role = serializer.validated_data['role']
        user.save(update_fields=['role'])

        return success_response(
            data={'id': user.id, 'role': user.role},
            message='角色变更成功',
            request_id=getattr(request, 'request_id', ''),
        )


class MeView(APIView):
    """GET /api/accounts/me/ — 当前用户信息"""
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['用户管理'],
        summary='当前用户信息',
        description=(
            '获取当前已认证用户的详细信息。\n\n'
            '**响应字段**（data 内）：\n'
            '| 字段 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| id | int | 用户 ID |\n'
            '| username | string | 用户名 |\n'
            '| email | string | 邮箱 |\n'
            '| role | string | 角色 |\n'
            '| phone | string | 手机号 |\n'
            '| is_locked | bool | 是否被锁定 |\n'
            '| created_at | datetime | 创建时间 |'
        ),
        responses=UserSerializer,
        examples=[
            OpenApiExample(
                '当前用户信息（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'id': 1, 'username': 'admin', 'email': 'admin@example.com',
                        'role': 'admin', 'phone': '', 'is_locked': False,
                        'created_at': '2025-01-01T00:00:00+08:00',
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '未认证（401）',
                value={
                    'code': 40100, 'message': '身份认证信息未提供',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['401'],
            ),
        ],
    )
    def get(self, request):
        serializer = UserSerializer(request.user)
        return success_response(
            data=serializer.data,
            request_id=getattr(request, 'request_id', ''),
        )
