"""
accounts 序列化器 — 注册/登录/找回密码/用户管理
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

User = get_user_model()


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """自定义 JWT 登录 — 增加角色信息到 token claims"""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['username'] = user.username
        token['role'] = user.role
        return token

    def validate(self, attrs):
        username = attrs.get('username', '')
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            raise serializers.ValidationError('用户名或密码错误')

        # 检查锁定
        if user.is_account_locked():
            raise serializers.ValidationError('账户已锁定，请稍后再试')

        try:
            data = super().validate(attrs)
        except Exception:
            # 登录失败 — 记录失败次数
            user.record_login_failure()
            # 如果刚好达到锁定阈值，立即返回锁定提示
            if user.is_locked:
                raise serializers.ValidationError('账户已锁定，请稍后再试')
            raise serializers.ValidationError('用户名或密码错误')

        # 登录成功 — 重置失败计数
        user.reset_login_failures()
        data['user'] = {
            'id': user.id,
            'username': user.username,
            'role': user.role,
        }
        return data


class RegisterSerializer(serializers.ModelSerializer):
    """注册序列化器"""
    password = serializers.CharField(write_only=True, min_length=8, validators=[validate_password])
    password_confirm = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'password_confirm', 'phone']

    def validate(self, attrs):
        if attrs['password'] != attrs.pop('password_confirm'):
            raise serializers.ValidationError({'password_confirm': '两次密码不一致'})
        return attrs

    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data.get('email', ''),
            password=validated_data['password'],
            phone=validated_data.get('phone', ''),
            role='viewer',  # 新注册用户默认 viewer，禁止自助提权
        )
        return user


class PasswordResetRequestSerializer(serializers.Serializer):
    """密码重置请求 — 发送 token"""
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """密码重置确认 — 验证 token + 设置新密码"""
    token = serializers.CharField()
    new_password = serializers.CharField(min_length=8, validators=[validate_password])
    new_password_confirm = serializers.CharField()

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({'new_password_confirm': '两次密码不一致'})
        return attrs


class UserSerializer(serializers.ModelSerializer):
    """用户信息序列化器（管理用）"""
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'phone', 'role', 'is_active',
                  'is_locked', 'created_at', 'updated_at']
        read_only_fields = ['id', 'username', 'created_at', 'updated_at']


class UserRoleUpdateSerializer(serializers.Serializer):
    """角色变更序列化器 — 仅 admin 可操作"""
    role = serializers.ChoiceField(choices=User.ROLE_CHOICES)

    def validate_role(self, value):
        request = self.context.get('request')
        if request and request.user.role != 'admin':
            raise serializers.ValidationError('仅管理员可变更角色')
        return value
