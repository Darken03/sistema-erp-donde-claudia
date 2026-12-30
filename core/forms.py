import io
import os
from django import forms
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms import inlineformset_factory
from PIL import Image
from .models import Producto, Categoria, CategoriaTienda, Empleado, PresentacionProducto, PerfilUsuario, Almacen, ConfiguracionTienda

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass


def _es_heic(nombre, content_type=None):
    ext = os.path.splitext(nombre or '')[1].lower()
    if ext in ('.heic', '.heif'):
        return True
    ct = (content_type or '').lower()
    return ct in ('image/heic', 'image/heif', 'image/heic-sequence', 'image/heif-sequence')


def _convertir_a_webp(upload, max_lado=1600, calidad=85):
    """Convierte una imagen subida a WebP (mismo recorte, fondo si hay alfa)."""
    upload.seek(0)
    img = Image.open(upload)
    img.load()
    if img.mode in ('RGBA', 'LA', 'PA'):
        try:
            if img.getchannel('A').getextrema() == (255, 255):
                img = img.convert('RGB')
        except Exception:
            img = img.convert('RGB')
    elif img.mode != 'RGB':
        img = img.convert('RGB')
    # Limita a max_lado px para no guardar fotos gigantes de celular.
    img.thumbnail((max_lado, max_lado), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format='WEBP', quality=calidad, method=6)
    buf.seek(0)
    base = os.path.splitext(getattr(upload, 'name', 'foto') or 'foto')[0]
    return SimpleUploadedFile(f'{base}.webp', buf.read(), content_type='image/webp')


def _es_webp(nombre, content_type=None):
    ext = os.path.splitext(nombre or '')[1].lower()
    if ext == '.webp':
        return True
    return (content_type or '').lower() == 'image/webp'


def _convertir_a_jpeg(uploaded_file):
    """Convierte un archivo subido (HEIC/HEIF) a JPEG en memoria."""
    uploaded_file.seek(0)
    img = Image.open(uploaded_file)
    if getattr(img, 'format', None) in ('HEIF', 'HEIC'):
        pass
    if img.mode in ('RGBA', 'LA', 'PA'):
        fondo = Image.new('RGB', img.size, (255, 255, 255))
        fondo.paste(img, mask=img.split()[-1])
        img = fondo
    else:
        img = img.convert('RGB')
    # Limita a 1920px para no guardar fotos gigantes de celular
    img.thumbnail((1920, 1920), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=90, optimize=True)
    buf.seek(0)
    base = os.path.splitext(getattr(uploaded_file, 'name', 'foto') or 'foto')[0]
    return SimpleUploadedFile(f'{base}.jpg', buf.read(), content_type='image/jpeg')


class ProductoForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Convierte ANTES de que ImageField valide: si no, el .heic
        # falla con "Suba una imagen valida" y clean_imagen ni se ejecuta.
        try:
            f = self.files.get('imagen') if hasattr(self, 'files') and self.files else None
        except Exception:
            f = None
        if f and _es_heic(getattr(f, 'name', ''), getattr(f, 'content_type', '')):
            try:
                convertido = _convertir_a_jpeg(f)
                if hasattr(self.files, 'setlist'):
                    self.files.setlist('imagen', [convertido])
                else:
                    self.files['imagen'] = convertido
            except Exception:
                pass

    def clean_imagen(self):
        f = self.cleaned_data.get('imagen')
        if not f:
            return f
        nombre = getattr(f, 'name', '') or ''
        content_type = getattr(f, 'content_type', '') if hasattr(f, 'content_type') else ''
        if _es_heic(nombre, content_type):
            try:
                # HEIC -> JPEG intermedio (luego cae al WebP de abajo).
                f = _convertir_a_jpeg(f)
                nombre, content_type = f.name, f.content_type
            except Exception:
                raise forms.ValidationError(
                    'No se pudo leer la imagen HEIC. Cambie el iPhone a '
                    'Ajustes > Camara > Formatos > Mas compatible o use JPG.'
                )
        if not _es_webp(nombre, content_type) and hasattr(f, 'content_type'):
            # Archivo recién subido en otro formato: normalizar a WebP.
            try:
                return _convertir_a_webp(f)
            except Exception:
                raise forms.ValidationError(
                    'No se pudo procesar la imagen. Use JPG, PNG o WebP.')
        return f

    class Meta:
        model = Producto
        fields = [
            'codigo', 'codigo_barras', 'nombre', 'descripcion', 'categoria', 'unidad_medida',
            'precio_compra', 'precio_venta', 'stock', 'stock_minimo',
            'permite_decimal', 'en_carrusel', 'imagen', 'activo'
        ]
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'SKU interno'}),
            'codigo_barras': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. 6901234567892', 'autocomplete': 'off'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre del producto'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'unidad_medida': forms.Select(attrs={'class': 'form-select'}),
            'precio_compra': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'precio_venta': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'stock': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'}),
            'stock_minimo': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'}),
            'permite_decimal': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'en_carrusel': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'imagen': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        help_texts = {
            'permite_decimal': 'Actívelo para vender fracciones con 3 decimales (ej. 2.500 lb, 0.5 cartón).',
            'en_carrusel': 'CARRUSEL: si lo marca, aparecerá en el carrusel del mostrador tras 30 s sin productos en el carrito.',
            'stock': 'Stock en UNIDAD BASE (lb para cerdo, und para huevo). Admite 3 decimales.',
        }


class PresentacionProductoForm(forms.ModelForm):
    class Meta:
        model = PresentacionProducto
        fields = ['nombre', 'factor', 'precio', 'es_default', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Libra, Media libra, Unidad, Docena, Cartón 30, Medio cartón'}),
            'factor': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0.001'}),
            'precio': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'es_default': forms.CheckboxInput(attrs={'class': 'form-check-input pres-default'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        help_texts = {
            'factor': 'Unidades base por 1 de esta presentación (Libra=1, Media libra=0.5, Docena=12, Cartón 30=30, Medio cartón=15).',
            'precio': 'Precio MANUAL de esta presentación.',
        }

    def clean_factor(self):
        f = self.cleaned_data.get('factor')
        if f is not None and f <= 0:
            raise forms.ValidationError('El factor debe ser mayor a 0.')
        return f


PresentacionFormSet = inlineformset_factory(
    Producto, PresentacionProducto,
    form=PresentacionProductoForm,
    extra=1, can_delete=True,
)


class AlmacenForm(forms.ModelForm):
    class Meta:
        model = Almacen
        fields = ['nombre', 'descripcion', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre del almacén'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_nombre(self):
        nombre = (self.cleaned_data.get('nombre') or '').strip()
        if not nombre:
            raise forms.ValidationError('El nombre es obligatorio.')
        qs = Almacen.objects.filter(nombre__iexact=nombre)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('Ya existe un almacén con ese nombre.')
        return nombre


class ConfigTiendaForm(forms.ModelForm):
    class Meta:
        model = ConfiguracionTienda
        fields = ['nombre_tienda', 'logo', 'telefono', 'direccion', 'categoria_fondo']
        widgets = {
            'nombre_tienda': forms.TextInput(attrs={'class': 'form-control'}),
            'logo': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control'}),
            'categoria_fondo': forms.Select(attrs={'class': 'form-select'}),
        }


class ConfigAparienciaForm(forms.ModelForm):
    class Meta:
        model = ConfiguracionTienda
        fields = ['color_acento', 'tema_por_defecto']
        widgets = {
            'color_acento': forms.TextInput(attrs={'class': 'form-control', 'type': 'color'}),
            'tema_por_defecto': forms.Select(attrs={'class': 'form-select'}),
        }


class ConfigRegionalForm(forms.ModelForm):
    class Meta:
        model = ConfiguracionTienda
        fields = ['moneda', 'simbolo_moneda', 'impuesto_defecto', 'idioma']
        widgets = {
            'moneda': forms.TextInput(attrs={'class': 'form-control'}),
            'simbolo_moneda': forms.TextInput(attrs={'class': 'form-control'}),
            'impuesto_defecto': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'idioma': forms.Select(attrs={'class': 'form-select'}, choices=[('es', 'Español')]),
        }


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre', 'descripcion', 'padre', 'visible_store', 'icono',
                  'imagen', 'icono_imagen']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre de la categoria'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'padre': forms.Select(attrs={'class': 'form-select'}),
            'visible_store': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'icono': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '🎃 o bi-basket', 'maxlength': '30'}),
            'imagen': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'icono_imagen': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
        }
        labels = {
            'padre': 'Categoría padre (opcional)',
            'visible_store': 'Mostrar en la tienda (/store)',
            'icono': 'Icono (emoji o clase Bootstrap)',
            'imagen': 'Imagen de portada (tienda)',
            'icono_imagen': 'Icono de imagen (opcional)',
        }
        help_texts = {
            'icono': 'Emoji (🎃, 🍎) o clase Bootstrap Icons (bi-basket, bi-cup). Vacío = inicial del nombre.',
            'imagen': 'Portada grande de la categoría en /store. Recomendado: 1280×720 px (16:9), JPG/PNG/WebP. Si no se sube, se usa la foto de un producto.',
            'icono_imagen': 'Icono pequeño cuadrado. Recomendado: 256×256 px (1:1). Si no se sube, se usa el emoji de arriba.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # La padre no puede ser uno mismo ni uno de sus descendientes.
        qs = Categoria.objects.order_by('nombre')
        inst = getattr(self, 'instance', None)
        if inst is not None and inst.pk:
            excluidos = {inst.pk}
            pendientes = list(inst.hijas.all())
            while pendientes:
                h = pendientes.pop()
                if h.pk not in excluidos:
                    excluidos.add(h.pk)
                    pendientes.extend(list(h.hijas.all()))
            qs = qs.exclude(pk__in=excluidos)
        self.fields['padre'].queryset = qs
        self.fields['padre'].required = False


class CategoriaTiendaForm(forms.ModelForm):
    """Categoría de la vitrina /store: agrupa categorías del ERP bajo
    otro nombre (p. ej. «Botellas Rafa» → «Botellas»)."""

    class Meta:
        model = CategoriaTienda
        fields = ['nombre', 'icono', 'descripcion', 'imagen', 'icono_imagen',
                  'categorias', 'orden', 'activa']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej. Botellas'}),
            'icono': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '🍾 o bi-cup', 'maxlength': '30'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Texto que se muestra en la tarjeta de la tienda'}),
            'imagen': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'icono_imagen': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'categorias': forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
            'orden': forms.NumberInput(attrs={'class': 'form-control', 'min': '0'}),
            'activa': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        labels = {
            'categorias': 'Categorías del ERP que agrupa',
            'orden': 'Orden (menor sale primero)',
            'activa': 'Activa en la tienda',
            'imagen': 'Imagen de portada (tienda)',
            'icono_imagen': 'Icono de imagen (opcional)',
        }
        help_texts = {
            'icono': 'Emoji (🍾, 🧃) o clase Bootstrap Icons. Vacío = inicial del nombre.',
            'imagen': 'Portada grande en /store. Recomendado: 1280×720 px (16:9), JPG/PNG/WebP. Si no se sube, se usa la foto de un producto.',
            'icono_imagen': 'Icono pequeño cuadrado. Recomendado: 256×256 px (1:1). Si no se sube, se usa el emoji de arriba.',
            'categorias': 'Los productos de estas categorías (y sus hijas) salen juntos '
                          'bajo este nombre en /store. La categoría ERP debe estar '
                          '«Mostrar en la tienda» para que sus productos aparezcan.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['orden'].required = False
        # Marcar las categorías del ERP ocultas de la tienda: si el admin
        # las agrupa, sus productos NO van a salir y conviene verlo aquí.
        ocultas = set(Categoria.objects.filter(
            visible_store=False).values_list('pk', flat=True))

        def _etiqueta(c):
            if c.pk in ocultas:
                return '🚫 %s — oculta en la tienda' % c.nombre
            return c.nombre

        self.fields['categorias'].label_from_instance = _etiqueta


class EmpleadoForm(forms.ModelForm):
    username = forms.CharField(
        max_length=150,
        label='Usuario',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre de usuario', 'autocomplete': 'username'})
    )
    password = forms.CharField(
        max_length=128,
        label='Contrasena',
        required=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Contrasena', 'autocomplete': 'new-password'})
    )
    first_name = forms.CharField(
        max_length=150,
        label='Nombre',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nombre'})
    )
    last_name = forms.CharField(
        max_length=150,
        label='Apellido',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Apellido'})
    )
    rol = forms.ChoiceField(
        label='Rol',
        choices=PerfilUsuario.ROLES,
        widget=forms.Select(attrs={'class': 'form-select'}),
        help_text='Almacenero: solo gestiona el almacén (sin POS ni turnos).',
    )

    class Meta:
        model = Empleado
        fields = ['salario', 'activo']
        widgets = {
            'salario': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        self.user_instance = kwargs.pop('user_instance', None)
        super().__init__(*args, **kwargs)
        if self.user_instance:
            self.fields['username'].initial = self.user_instance.username
            self.fields['first_name'].initial = self.user_instance.first_name
            self.fields['last_name'].initial = self.user_instance.last_name
            self.fields['password'].required = False
            self.fields['password'].help_text = 'Dejar vacio para no cambiar la contrasena'
            try:
                self.fields['rol'].initial = self.user_instance.perfil.rol
            except PerfilUsuario.DoesNotExist:
                pass
        else:
            self.fields['password'].required = True

    def clean_username(self):
        username = self.cleaned_data['username']
        qs = User.objects.filter(username=username)
        if self.user_instance:
            qs = qs.exclude(pk=self.user_instance.pk)
        if qs.exists():
            raise forms.ValidationError('Este nombre de usuario ya esta en uso.')
        return username

    def save(self, commit=True):
        empleado = super().save(commit=False)
        if self.user_instance:
            user = self.user_instance
        else:
            user = User()
        user.username = self.cleaned_data['username']
        user.first_name = self.cleaned_data['first_name']
        user.last_name = self.cleaned_data['last_name']
        password = self.cleaned_data.get('password')
        if password:
            user.set_password(password)
        if commit:
            user.save()
            empleado.user = user
            empleado.save()
            perfil, _ = PerfilUsuario.objects.get_or_create(user=user)
            perfil.rol = self.cleaned_data.get('rol', 'cajero')
            perfil.save()
        return empleado
